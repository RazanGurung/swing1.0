"""Versioned atomic JSON snapshots for the dashboard. The dashboard never opens a research database.

Files under ~/jev-lab/research/runtime/execution-intelligence/: status summary opportunities entries exits positions simulations policies portfolios comparisons learning
incidents .json, trades/*.json and integration/*.json; manifest.json is written last and is the commit marker. Every file carries schema_version, snapshot_id,
generated_at and expires_at. A figure that is unavailable is null with a reason, never zero. SHADOW RESEARCH ONLY."""
import json
import os

import configuration as C
import stats
from evaluation import performance as perf
from simulation import evidence as EV

SCHEMA = 1
FRESH_MS = 20 * 60_000
MAX_TRADES = 60
KEY = ("central_original@1", "immediate_entry@1", "adaptive_entry@1", "adaptive_stop@1", "adaptive_profit@1", "adaptive_execution@1", "adaptive_risk_execution@1")
PRIMARY = "adaptive_execution@1"


def iso(ms):
    import datetime
    return None if ms is None else datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _j(x, default=None):
    try:
        return json.loads(x) if x else default
    except (TypeError, ValueError):
        return default


def _write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
    json.loads(raw)
    tmp.write_text(raw, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def env(name, data, now, freshness):
    return dict(schema_version=SCHEMA, snapshot_id=stats.digest([name, now])[:20], generated_at=iso(now), expires_at=iso(now + FRESH_MS), mode="SHADOW_ONLY", production_activation=False,
                source_freshness=freshness, data=data)


def _num(x):
    return x if isinstance(x, (int, float)) and x == x and abs(x) != float("inf") else None


def _pol(db):
    return {p["policy_id"]: p for p in db.execute("SELECT * FROM exec_policies ORDER BY stage, created_ms, policy_id")}


# ---------------------------------------------------------------- conclusions
def conclusion(db, proto):
    """One honest, rule-based statement. It can only be a confirmed improvement if a frozen review confirmed one."""
    reviews = db.execute("SELECT policy_id, verdict FROM statistical_reviews").fetchall()
    pending = db.execute("SELECT COUNT(*) FROM execution_decisions d JOIN opportunities o USING(asset,start_ms) WHERE d.policy_id<>'central_original@1' AND o.horizon_ms < ? "
                         "AND NOT EXISTS (SELECT 1 FROM simulations s WHERE s.policy_id=d.policy_id AND s.asset=d.asset AND s.start_ms=d.start_ms)", (db.execute("SELECT COALESCE(MAX(ingested_ms),0) FROM opportunities").fetchone()[0],)).fetchone()[0]
    sims = db.execute("SELECT COUNT(*), SUM(status='UNRESOLVED') FROM simulations WHERE policy_id<>'central_original@1'").fetchone()
    unresolved = (sims[1] or 0) / sims[0] if sims[0] else 0
    if any(r["verdict"] == "CONFIRMED_IMPROVEMENT" for r in reviews):
        return "EXECUTION_IMPROVEMENT_CONFIRMED", "a frozen prospective review confirmed at least one execution policy"
    if sims[0] and unresolved > 0.3:
        return "POSITION_SIMULATION_INCOMPLETE", f"{unresolved:.0%} of simulations are unresolved (missing market path or funding)"
    if reviews:
        ad = [r for r in reviews if "adaptive" in r["policy_id"] or r["policy_id"].startswith("combo_")]
        if ad:
            return "ADAPTIVE_EXECUTION_UNDERPERFORMING", "reviewed adaptive/combined policies did not confirm an improvement"
        return "NO_CONFIRMED_IMPROVEMENT", "frozen reviews completed without a confirmed improvement"
    central = perf.rows(db, "central_original@1", "PROSPECTIVE")
    return "INSUFFICIENT_EVIDENCE", f"no frozen review is possible yet: {len(central)} prospective Central results so far; {proto['review']['min_complete_prospective_weeks']} complete prospective weeks are required"


# ---------------------------------------------------------------- policy tables
def policy_table(db, proto, anchor):
    init = proto["account"]["initial_equity_usd"]
    pol = _pol(db)
    central = perf.rows(db, "central_original@1")
    base = perf.rows(db, "immediate_entry@1")
    out = []
    for pid, p in pol.items():
        rows = perf.rows(db, pid)
        if not rows and p["role"] == "challenger":
            pass
        st = db.execute("SELECT verdict, reason FROM policy_status WHERE policy_id=?", (pid,)).fetchone()
        windows = {}
        for wname, hours in [("lifetime", None)] + list(proto["windows_hours"].items()):
            w = perf.window_filter(rows, hours, anchor)
            ent = dict(metrics=perf.metrics(w, init) if w else None)
            for versus, vr in (("central_original@1", central), ("immediate_entry@1", base)):
                if pid != versus:
                    for prov in ("ALL", "PROSPECTIVE", "HISTORICAL_RECONSTRUCTION"):
                        sel = w if prov == "ALL" else [r for r in w if r["provenance"] == prov]
                        s = perf.summarize(perf.paired(sel, vr))
                        ent[f"vs_{versus.split('@')[0]}_{prov.lower()}"] = s
            if ent.get("metrics"):
                ent["metrics"].pop("curve", None)
            windows[wname] = ent
        pairs = perf.paired(rows, central) if pid != "central_original@1" else []
        pro = sum(1 for r in rows if r["provenance"] == "PROSPECTIVE")
        label = perf.evidence_label(len(pairs), pro, perf.summarize(pairs), st["verdict"] if st else None) if pid != "central_original@1" else "BENCHMARK"
        allrows = perf.rows(db, pid, resolved_only=False)
        out.append(dict(policy_id=pid, kind=p["kind"], stage=p["stage"], role=p["role"], entry=_j(p["entry_cfg"]), exit=_j(p["exit_cfg"]), risk=_j(p["risk_cfg"]), requires=p["requires"],
                        separate_objective=bool(p["separate_objective"]), parent=p["parent"], evidence_label=label, status=dict(verdict=st["verdict"], reason=st["reason"]) if st else None,
                        decisions=db.execute("SELECT COUNT(*) FROM execution_decisions WHERE policy_id=?", (pid,)).fetchone()[0], resolved=len(rows), unresolved=len(allrows) - len(rows),
                        prospective=pro, windows=windows))
    return out


def _awaiting(eng, p):
    req = p["requires"]
    if req == "regime" and not eng.regime.available:
        return "awaiting Market Regime Intelligence (not connected)"
    if req == "risk" and eng.risk_health["status"] != "available":
        return "awaiting the Autonomous Risk Intelligence snapshot (not available)"
    return None


def _curve(db, pid, init):
    rows = perf.rows(db, pid)
    acct, pts = init, [dict(t=None, equity=init)]
    for r in sorted(rows, key=lambda r: (r["time"], r["asset"])):
        acct += r["net"]
        pts.append(dict(t=iso(r["time"]), equity=round(acct, 6)))
    return pts[-300:]


# ---------------------------------------------------------------- publish
def publish(db, paths, now, proto, eng=None):
    out = paths.publish
    init = proto["account"]["initial_equity_usd"]
    anchor = perf.anchor_ms(db)
    n_opp = db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
    n_set = db.execute("SELECT COUNT(*) FROM simulations WHERE net_pnl_usd IS NOT NULL").fetchone()[0]
    sh = {r["source"]: dict(status=r["status"], at=iso(r["at_ms"]), latest_source=iso(r["latest_source_ms"]), detail=r["detail"]) for r in db.execute("SELECT * FROM source_health")}
    fresh = dict(central_ledger=sh.get("central_ledger"), central_code=sh.get("central_code"), latest_result=iso(anchor))
    names = {}
    docs = {}

    def doc(key, data, file=None):
        names[key] = file or key
        docs[key] = env(key, data, now, fresh)

    # ---- status: last attempted vs last successful vs current state (a finished cycle is never published as still running)
    runs = db.execute("SELECT * FROM engine_runs ORDER BY run_id DESC LIMIT 12").fetchall()
    last = runs[0] if runs else None
    last_ok = next((r for r in runs if r["status"] == "COMPLETED"), None)
    running = [r for r in runs if r["status"] == "RUNNING" and now - r["started_ms"] < 15 * 60_000]
    tasks = {r["task"]: dict(last_attempt=iso(r["last_started_ms"]), last_finished=iso(r["last_finished_ms"]), last_success=iso(r["last_success_ms"]), state=r["last_status"],
                             completed_runs=r["completed_runs"], detail=_j(r["detail"], r["detail"])) for r in db.execute("SELECT * FROM task_state")}
    integrations = dict(
        central=dict(status=(sh.get("central_ledger") or {}).get("status", "not_connected")),
        regime=dict(status=eng.regime.health["status"] if eng else "unknown", detail=(eng.regime.health.get("detail") if eng else None), note="optional; absence never blocks this engine"),
        risk=dict(status=eng.risk_health["status"] if eng else "unknown", detail=(eng.risk_health.get("detail") if eng else None)),
        attribution_engine=dict(status="not_present", note="the full Trade Decision Attribution engine does not exist yet; this engine provides foundational attribution it can extend"),
        weighting=dict(status="not_connected", note="no integration required"))
    res = db.execute("SELECT * FROM resource_usage ORDER BY usage_id DESC LIMIT 1").fetchone()
    doc("status", dict(mode=C.MODE, production_activation=False, max_leverage=C.MAX_LEVERAGE, software=C.SOFTWARE_VERSION, protocol=proto["version"],
                       current_state="RUNNING" if running else "IDLE", last_attempted_run=dict(run_id=last["run_id"], mode=last["mode"], started=iso(last["started_ms"]), finished=iso(last["finished_ms"]), status=last["status"]) if last else None,
                       last_successful_run=dict(run_id=last_ok["run_id"], finished=iso(last_ok["finished_ms"]), mode=last_ok["mode"]) if last_ok else None,
                       completed_runs=db.execute("SELECT COUNT(*) FROM engine_runs WHERE status='COMPLETED'").fetchone()[0], next_scheduled=None,
                       next_scheduled_note="scheduling is owned by the systemd timers; this engine does not know its next tick", tasks=tasks, sources=sh, integrations=integrations,
                       resources=dict(loadavg=res["loadavg"], free_mem_mb=res["free_mem_mb"], free_disk_mb=res["free_disk_mb"], db_mb=res["db_mb"], decision=res["decision"]) if res else None,
                       pending_simulations=db.execute("SELECT COUNT(*) FROM execution_decisions d JOIN opportunities o USING(asset,start_ms) WHERE d.policy_id<>'central_original@1' AND NOT EXISTS "
                                                      "(SELECT 1 FROM simulations s WHERE s.policy_id=d.policy_id AND s.asset=d.asset AND s.start_ms=d.start_ms)").fetchone()[0],
                       unresolved_simulations=db.execute("SELECT COUNT(*) FROM simulations WHERE status='UNRESOLVED'").fetchone()[0],
                       reconciliation_mismatches=db.execute("SELECT COUNT(*) FROM reconciliations WHERE classification IN ('ACCOUNTING_MISMATCH','SOURCE_MISMATCH','LIQUIDATION_AMBIGUITY')").fetchone()[0],
                       resource_deferrals=db.execute("SELECT COUNT(*) FROM incidents WHERE kind='resource_deferral'").fetchone()[0],
                       stale_sources=[k for k, v in sh.items() if v["status"] in ("stale", "unavailable", "invalid")]))

    # ---- summary
    concl, why = conclusion(db, proto)
    central = perf.rows(db, "central_original@1")
    imm = perf.rows(db, "immediate_entry@1")
    fid = perf.summarize(perf.paired(imm, central, confirmable_only=False))
    champ = db.execute("SELECT policy_id, at_ms FROM champion_history ORDER BY id DESC LIMIT 1").fetchone()
    by_status = {r[0]: r[1] for r in db.execute("SELECT status, COUNT(*) FROM simulations GROUP BY status")}
    by_ev = {r[0]: r[1] for r in db.execute("SELECT evidence, COUNT(*) FROM simulations GROUP BY evidence")}
    doc("summary", dict(
        conclusion=concl, conclusion_reason=why, conclusions_possible=list(C.CONCLUSIONS),
        opportunities=dict(total=n_opp, prospective=db.execute("SELECT COUNT(*) FROM opportunities WHERE provenance='PROSPECTIVE'").fetchone()[0],
                           historical_reconstruction=db.execute("SELECT COUNT(*) FROM opportunities WHERE provenance='HISTORICAL_RECONSTRUCTION'").fetchone()[0],
                           central_completed=db.execute("SELECT COUNT(*) FROM central_outcomes").fetchone()[0], central_skips=db.execute("SELECT COUNT(*) FROM central_skips").fetchone()[0]),
        decisions=db.execute("SELECT COUNT(*) FROM execution_decisions").fetchone()[0], simulations=dict(total=sum(by_status.values()), by_status=by_status, by_evidence=by_ev),
        policies=dict(total=db.execute("SELECT COUNT(*) FROM exec_policies").fetchone()[0], active_experiments=db.execute("SELECT COUNT(*) FROM policy_status WHERE verdict NOT IN ('CONFIRMED_IMPROVEMENT','NO_CONFIRMED_IMPROVEMENT','REJECTED','DEGRADED')").fetchone()[0]),
        central_benchmark=(perf.metrics(central, init) | {"curve": None}) if central else None,
        simulator_fidelity=dict(note="immediate_entry@1 replays Central's own entry/exit rule through the simulator; the gap to Central's actual result measures simulator accuracy",
                                comparable=fid.get("n"), mean_difference_usd=fid.get("mean_usd"), total_difference_usd=fid.get("total_usd"),
                                reconciliation={r[0]: r[1] for r in db.execute("SELECT classification, COUNT(*) FROM reconciliations GROUP BY classification")}),
        research_champion=dict(policy_id=champ["policy_id"], since=iso(champ["at_ms"])) if champ else None, champion_note="no policy has passed the frozen review" if not champ else None,
        statement="SHADOW RESEARCH ONLY. Simulated trades and counts are not independent evidence; only the frozen prospective review can confirm an improvement.",
        best_preliminary=None))

    # ---- policies, portfolios, comparisons
    pt = policy_table(db, proto, anchor)
    for e in pt:
        if eng:
            e["awaiting_input"] = _awaiting(eng, _pol(db)[e["policy_id"]])
    docs["summary"]["data"]["best_preliminary"] = None
    ranked = [e for e in pt if e["role"] == "challenger" and e["windows"]["lifetime"].get("vs_central_original_all", {}).get("n", 0) >= 3]
    if ranked:
        b = max(ranked, key=lambda e: e["windows"]["lifetime"]["vs_central_original_all"]["mean_usd"])
        docs["summary"]["data"]["best_preliminary"] = dict(policy_id=b["policy_id"], evidence_label=b["evidence_label"], vs_central=b["windows"]["lifetime"]["vs_central_original_all"],
                                                           caution="preliminary observation on reconstructed and prospective results together; not a confirmed improvement")
    doc("policies", dict(policies=pt, windows=["lifetime"] + list(proto["windows_hours"]), evidence_classes=list(C.EVIDENCE)))
    doc("portfolios", dict(starting_equity_usd=init, curves={pid: _curve(db, pid, init) for pid in KEY if db.execute("SELECT 1 FROM exec_policies WHERE policy_id=?", (pid,)).fetchone()},
                           note="every portfolio starts from the same equity and is replayed through the same canonical capital ledger over the same opportunity set"))
    doc("comparisons", dict(windows={w: [dict(policy_id=e["policy_id"], metrics=e["windows"][w].get("metrics"), vs_central=e["windows"][w].get("vs_central_original_all"),
                                              vs_central_prospective=e["windows"][w].get("vs_central_original_prospective")) for e in pt if e["policy_id"] in KEY] for w in ["lifetime"] + list(proto["windows_hours"])}))

    # ---- entries / exits tables
    ent_rows = []
    for e in pt:
        if e["kind"] in ("entry", "replay", "adaptive") and e["policy_id"] != "adaptive_stop@1" and e["policy_id"] != "adaptive_profit@1":
            rows = perf.rows(db, e["policy_id"], resolved_only=False)
            traded = [r for r in rows if r["status"] in ("SETTLED", "LIQUIDATED")]
            ent_rows.append(dict(policy_id=e["policy_id"], opportunities=len(rows), filled=len(traded), fill_rate=round(len(traded) / len(rows), 4) if rows else None,
                                 expired=sum(1 for r in rows if "EXPIRED" in r["flags"]), skipped=sum(1 for r in rows if "SKIPPED" in r["flags"]),
                                 vs_immediate=e["windows"]["lifetime"].get("vs_immediate_entry_all"), vs_central=e["windows"]["lifetime"].get("vs_central_original_all"), evidence_label=e["evidence_label"]))
    doc("entries", dict(table=ent_rows, entry_quality_classes=["FAVOURABLE_ENTRY", "ACCEPTABLE_ENTRY", "EXPENSIVE_ENTRY", "LATE_ENTRY", "LOW_LIQUIDITY", "EXCESSIVE_SPREAD", "INVALIDATED_OPPORTUNITY", "UNCERTAIN"],
                        note="waiting policies expire without chasing; an expired entry is a real zero-exposure result, not a missing one"))
    ex_rows = []
    for e in pt:
        if e["kind"] in ("exit", "adaptive") and e["policy_id"] not in ("adaptive_entry@1",):
            rows = perf.rows(db, e["policy_id"])
            tr = [r for r in rows if r["status"] in ("SETTLED", "LIQUIDATED") and r["mfe"]]
            gb = [max(0.0, r["mfe"] - r["gross"]) for r in tr if r["gross"] is not None]
            ex_rows.append(dict(policy_id=e["policy_id"], separate_objective=e["separate_objective"], resolved=len(rows), mean_profit_given_back_usd=round(sum(gb) / len(gb), 6) if gb else None,
                                vs_central=e["windows"]["lifetime"].get("vs_central_original_all"), vs_immediate=e["windows"]["lifetime"].get("vs_immediate_entry_all"),
                                evidence_label=e["evidence_label"], awaiting_input=e.get("awaiting_input"),
                                dormant=sum(1 for r in perf.rows(db, e["policy_id"]) if "RULE_DORMANT" in r["flags"])))
    holds = [e for e in pt if e["policy_id"].startswith("exit_hold_")]
    doc("exits", dict(table=ex_rows, holding_duration_research=[dict(policy_id=e["policy_id"], hold_ms=e["exit"].get("hold_ms"), vs_central=e["windows"]["lifetime"].get("vs_central_original_all"),
                                                                   note="shortens Central's objective, so it is a separately registered strategy") for e in holds]))

    # ---- positions (live), current opportunities, leverage/margin matrix
    live = db.execute("SELECT body, at_ms FROM live_state WHERE key='open_positions'").fetchone()
    cur_opps = []
    for a in C.ASSETS:
        o = db.execute("SELECT * FROM opportunities WHERE asset=? ORDER BY start_ms DESC LIMIT 1", (a,)).fetchone()
        if not o:
            continue
        decs = [dict(policy_id=d["policy_id"], action=d["entry_action"], leverage=d["leverage"], margin_usd=d["margin_usd"], reason=d["reason"], expires=iso(d["expires_ms"]), provenance=d["provenance"])
                for d in db.execute("SELECT * FROM execution_decisions WHERE asset=? AND start_ms=? ORDER BY policy_id", (a, o["start_ms"]))]
        cur_opps.append(dict(asset=a, central_direction="LONG" if o["side"] == 1 else "SHORT", probability_up=o["p"], target_open=iso(o["start_ms"]), entered=iso(o["entry_at_ms"]),
                             horizon=iso(o["horizon_ms"]), central_leverage=o["central_leverage"], provenance=o["provenance"], decisions=decs, regime=None, regime_note="Market Regime Intelligence not connected" if not (eng and eng.regime.available) else None))
    doc("opportunities", dict(current=cur_opps, recent=[dict(asset=r["asset"], target_open=iso(r["start_ms"]), direction="LONG" if r["side"] == 1 else "SHORT", provenance=r["provenance"],
                                                           central_leverage=r["central_leverage"], central_pnl_usd=_num(db.execute("SELECT pnl_usd FROM central_outcomes WHERE asset=? AND start_ms=?", (r["asset"], r["start_ms"])).fetchone()[0] if db.execute("SELECT 1 FROM central_outcomes WHERE asset=? AND start_ms=?", (r["asset"], r["start_ms"])).fetchone() else None))
                                                      for r in db.execute("SELECT * FROM opportunities ORDER BY start_ms DESC LIMIT 60")],
                             skipped_by_central=[dict(asset=r["asset"], target_open=iso(r["start_ms"]), reason=r["reason"]) for r in db.execute("SELECT * FROM central_skips ORDER BY start_ms DESC LIMIT 40")]))
    doc("positions", dict(open=_j(live["body"], []) if live else [], updated=iso(live["at_ms"]) if live else None,
                          note="mark-to-market only for open shadow positions; a result exists only after settlement" if live else "no monitor run has completed yet"))
    lev = []
    for p in pt:
        if p["kind"] in ("leverage", "replay", "central_actual"):
            rows = perf.rows(db, p["policy_id"])
            if rows:
                lev.append(dict(policy_id=p["policy_id"], leverage=(rows[0]["leverage"] if p["kind"] == "leverage" else "central"), n=len(rows), net_pnl_usd=round(sum(r["net"] for r in rows), 6),
                                mean_usd=round(sum(r["net"] for r in rows) / len(rows), 6), liquidated=sum(1 for r in rows if r["liquidated"]), approximate=sum(1 for r in rows if r["approximate"]),
                                max_leverage=C.MAX_LEVERAGE, evidence=sorted({r["evidence"] for r in rows})))
    hind = [dict(asset=r["asset"], target_open=iso(r["start_ms"]), best_leverage=max(_j(r["vec"], {}), key=lambda k: _j(r["vec"])[k]) if _j(r["vec"]) else None, note="HINDSIGHT_ONLY: not knowable at entry")
            for r in []]
    doc("simulations", dict(leverage_matrix=lev, maximum_leverage=C.MAX_LEVERAGE, venue_maximum_note="a venue maximum above 20x never raises JEV's ceiling",
                            by_evidence={r[0]: r[1] for r in db.execute("SELECT evidence, COUNT(*) FROM simulations GROUP BY evidence")},
                            scaled_estimates_note="proportional PnL scaling is retained only as a labelled diagnostic and is never used for a confirmed claim", hindsight=hind))

    # ---- learning
    mis = [dict(mistake_id=r["mistake_id"], kind=r["kind"], asset=r["asset"], description=r["description"], occurrences=r["occurrences"], eligible=r["eligible"], impact_usd=_num(r["impact_usd"]),
                contexts=_j(r["contexts"]), status=r["status"], learned=bool(r["learned"]), evidence_quality=r["evidence_quality"], first=iso(r["first_ms"]), last=iso(r["last_ms"]),
                recurrence_after_correction=r["recurrence_after"]) for r in db.execute("SELECT * FROM mistakes ORDER BY occurrences DESC LIMIT 40")]
    fnd = [dict(finding_id=r["finding_id"], finding=r["finding"], policy_id=r["policy_id"], evidence_n=r["evidence_n"], historical_n=r["historical_n"], prospective_n=r["prospective_n"], status=r["status"], effect_usd=_num(r["effect_usd"]))
           for r in db.execute("SELECT * FROM findings ORDER BY evidence_n DESC LIMIT 60")]
    ma = {r[0]: r[1] for r in db.execute("SELECT kind, COUNT(*) FROM missed_avoided GROUP BY kind")}
    doc("learning", dict(findings=fnd, mistakes=mis, missed_avoided=dict(counts=ma, note="HINDSIGHT_ONLY labels; a skipped profitable opportunity is not automatically a mistake"),
                         research_memory=[dict(finding=r["finding"], outcome=r["outcome"], status=r["status"], policy_id=r["policy_id"]) for r in db.execute("SELECT * FROM research_memory ORDER BY created_ms DESC LIMIT 40")],
                         promotions=[dict(policy_id=r["policy_id"], level=r["level"], decision=r["decision"], at=iso(r["decided_ms"])) for r in db.execute("SELECT * FROM promotion_decisions ORDER BY decided_ms")],
                         levels_note="Level 3 (active paper integration) is disabled and cannot be enabled by this engine; real trading is out of scope.",
                         note="No narrative is generated: every finding is a measured difference with its sample size and evidence status."))
    doc("incidents", dict(incidents=[dict(kind=r["kind"], ref=r["ref"], detail=r["detail"], first=iso(r["first_ms"]), last=iso(r["last_ms"]), count=r["count"]) for r in db.execute("SELECT * FROM incidents ORDER BY last_ms DESC LIMIT 60")],
                          reconciliation=[dict(asset=r["asset"], target_open=iso(r["start_ms"]), classification=r["classification"], recorded_pnl_usd=r["recorded_pnl"], replay_pnl_usd=r["replay_pnl"], difference_usd=r["difference"])
                                          for r in db.execute("SELECT * FROM reconciliations ORDER BY start_ms DESC LIMIT 60")]))

    # ---- trades (replay data)
    index = []
    for o in db.execute("SELECT o.*, c.pnl_usd AS cp, c.exit_at_ms, c.exit_px, c.exit_reason FROM opportunities o LEFT JOIN central_outcomes c USING(asset,start_ms) ORDER BY o.start_ms DESC LIMIT ?", (MAX_TRADES,)):
        key = f"{o['asset']}-{o['start_ms']}"
        sims = [dict(policy_id=s["policy_id"], status=s["status"], evidence=s["evidence"], approximate=bool(s["approximate"]), net_pnl_usd=s["net_pnl_usd"], entry_px=s["entry_px"], exit_px=s["exit_px"], entry=iso(s["entry_ms"]),
                     exit=iso(s["exit_ms"]), exit_reason=s["exit_reason"], leverage=s["leverage"], margin_usd=s["margin_usd"], liquidated=bool(s["liquidated"]), flags=_j(s["flags"], []), mfe_usd=s["mfe_usd"], mae_usd=s["mae_usd"],
                     events=[_j(e["body"]) for e in db.execute("SELECT body FROM position_events WHERE simulation_id=? ORDER BY seq", (s["simulation_id"],))],
                     lifecycle=[dict(state=e["new_state"], at=iso(e["t_ms"]), trigger=e["trigger"]) for e in db.execute("SELECT * FROM position_lifecycle WHERE simulation_id=? ORDER BY seq", (s["simulation_id"],))])
                for s in db.execute("SELECT * FROM simulations WHERE asset=? AND start_ms=? ORDER BY policy_id", (o["asset"], o["start_ms"]))]
        path = db.execute("SELECT body FROM live_state WHERE key=?", (f"path:{o['asset']}:{o['start_ms']}",)).fetchone()
        attr = db.execute("SELECT body FROM attributions WHERE asset=? AND start_ms=?", (o["asset"], o["start_ms"])).fetchone()
        rec = db.execute("SELECT classification, difference FROM reconciliations WHERE asset=? AND start_ms=?", (o["asset"], o["start_ms"])).fetchone()
        _write(out / "trades" / f"{key}.json", env("trade:" + key, dict(
            asset=o["asset"], target_open=iso(o["start_ms"]), direction="LONG" if o["side"] == 1 else "SHORT", probability_up=o["p"], provenance=o["provenance"], central=dict(
                entered=iso(o["entry_at_ms"]), entry_px=o["entry_px"], leverage=o["central_leverage"], margin_usd=o["central_margin_usd"], exit=iso(o["exit_at_ms"]), exit_px=o["exit_px"], exit_reason=o["exit_reason"], pnl_usd=_num(o["cp"])),
            horizon=iso(o["horizon_ms"]), path=_j(path["body"]) if path else None, path_note="downsampled public mark path; unavailable until the trade has been attributed" if not path else "downsampled public mark path (about every 4 minutes)",
            simulations=sims, attribution=_j(attr["body"]) if attr else None, reconciliation=dict(rec) if rec else None, regime_changes=None,
            regime_note="Market Regime Intelligence not connected; no regime evidence is shown", funding_events="included in each simulation's net result; per-event listing is not retained",
            replay_note="read-only historical replay; nothing here can place or change an order"), now, fresh))
        index.append(dict(key=key, asset=o["asset"], target_open=iso(o["start_ms"]), direction="LONG" if o["side"] == 1 else "SHORT", central_pnl_usd=_num(o["cp"]), policies=len(sims)))
    _write(out / "trades" / "index.json", env("trades", dict(trades=index), now, fresh))

    # ---- integration contracts (read-only, versioned, SHADOW_ONLY)
    ro = []
    for s in db.execute("SELECT s.*, d.entry_action, d.risk_source, d.risk_ref FROM simulations s JOIN execution_decisions d USING(policy_id,asset,start_ms) WHERE s.policy_id<>'central_original@1' "
                        "AND (s.policy_id LIKE 'fixed_leverage_%' OR s.policy_id LIKE 'adaptive_risk%') ORDER BY s.start_ms DESC LIMIT 200"):
        ro.append(dict(schema_version=1, opportunity_id=f"{s['asset']}:{s['start_ms']}", policy_id=s["policy_id"], asset=s["asset"], leverage=C.check_leverage(s["leverage"]), margin_usd=s["margin_usd"], notional_usd=s["notional_usd"],
                       simulation_status=s["status"], settlement_method="POSITION_SPECIFIC", approximate=bool(s["approximate"]), evidence=s["evidence"], net_pnl_usd=s["net_pnl_usd"], liquidated=bool(s["liquidated"]),
                       risk_source=s["risk_source"], risk_ref=s["risk_ref"], simulated_at=iso(s["simulated_ms"]), maximum_leverage=C.MAX_LEVERAGE, production_activation=False))
    _write(out / "integration" / "risk-outcomes.json", env("risk-outcomes", dict(outcomes=ro, contract="risk-outcomes-v1",
                                                                              note="position-specific outcomes a risk engine may consume; frozen earlier experiments are never rewritten, a new methodology needs a new protocol"), now, fresh))
    _write(out / "integration" / "attribution-findings.json", env("attribution-findings", dict(mistakes=mis, attributed=db.execute("SELECT COUNT(*) FROM attributions").fetchone()[0],
                                                                                           contract="attribution-foundation-v1", note="foundational attribution a future Trade Decision Attribution engine can extend"), now, fresh))
    _write(out / "integration" / "regime-performance.json", env("regime-performance", dict(available=bool(eng and eng.regime.available), reason=None if (eng and eng.regime.available) else "Market Regime Intelligence is not connected; no regime evidence is fabricated",
                                                                                         contract="regime-v1 (optional)"), now, fresh))
    items = []
    for a in C.ASSETS:
        o = db.execute("SELECT * FROM opportunities WHERE asset=? ORDER BY start_ms DESC LIMIT 1", (a,)).fetchone()
        d = db.execute("SELECT * FROM execution_decisions WHERE policy_id=? AND asset=? ORDER BY start_ms DESC LIMIT 1", (PRIMARY, a)).fetchone() if o else None
        if not d:
            continue
        pl = _j(d["plan"], {})
        items.append(dict(schema_version=1, mode="SHADOW_ONLY", asset=a, direction="LONG" if o["side"] == 1 else "SHORT", entry_action=d["entry_action"], entry_policy=(pl.get("entry") or {}).get("kind"),
                          exit_policy=(pl.get("exit") or {}).get("kind"), risk_policy=d["risk_source"], leverage=C.check_leverage(d["leverage"]), margin_usd=d["margin_usd"], notional_usd=d["notional_usd"], maximum_leverage=C.MAX_LEVERAGE,
                          evidence_status="PROSPECTIVE_TESTING" if d["provenance"] == "PROSPECTIVE" else "HISTORICAL_RECONSTRUCTION", evidence_ref=f"execution-intelligence/trades/{a}-{o['start_ms']}.json",
                          registered_at=iso(d["registered_ms"]), expires_at=iso(d["expires_ms"] if d["expires_ms"] > d["registered_ms"] else o["horizon_ms"]), production_activation=False))
    _write(out / "integration" / "central-execution-shadow.json", env("central-execution-shadow", dict(decisions=items, note="Illustrative interface for a future, separately approved integration. Nothing reads this to place or change an order. The risk engine's limits always win."), now, fresh))

    for k, d in docs.items():
        _write(out / f"{names[k]}.json", d)
    manifest = dict(files=sorted([f"{names[k]}.json" for k in docs] + ["trades/index.json", "integration/risk-outcomes.json", "integration/attribution-findings.json", "integration/regime-performance.json",
                                                                       "integration/central-execution-shadow.json"]), snapshot=stats.digest([now, n_opp, n_set])[:20])
    _write(out / "manifest.json", env("manifest", manifest, now, fresh))
    return dict(files=len(manifest["files"]) + 1, opportunities=n_opp, settled=n_set)
