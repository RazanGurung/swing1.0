"""Atomic, read-only snapshots of Fusion's state for the dashboard and the Go API (`/api/research/fusion/*`).

Every file is `{schema_version:1, snapshot_id, generated_at, expires_at, mode:"AUTONOMOUS_PAPER_ONLY", production_activation:false, banner, source_freshness, data}`.
All files of one publication share `generated_at` and `snapshot_id`; `manifest.json` is written last and is the commit marker (a reader that sees a different generation
treats the set as degraded). Files are replaced atomically. Nothing here contains credentials or raw database rows beyond what the pages show."""
import json
import os
import shutil
import sqlite3
from pathlib import Path

import evaluator as EV
import portfolio as PF
import resources
import stats
from configuration import ASSETS, BANNER, MAX_LEVERAGE, MODE, SOFTWARE_VERSION, dump

FRESH_MS = 6 * 3_600_000
SCHEMA = 1
MAX_DETAIL = 80



def _differs(a, b, tol=1e-9):
    """True when two recorded numbers differ. A missing value on one side only is a difference; missing on both is not."""
    if a is None or b is None:
        return (a is None) != (b is None)
    return abs(float(a) - float(b)) > tol


def _ablation_effects(db, primary):
    """Paired comparison of every non-primary portfolio with the primary on the same (asset, slot), from decisions already recorded.
    Counts what a removed or altered component changed: forecast probability, uncertainty, the final action (side or leverage), and position size.
    Read-only and additive: no decision is generated, and nothing here says the change was good or bad."""
    cols = "asset, slot, action, side, leverage, margin_usd, p_fused, uncertainty"
    base = {(r["asset"], r["slot"]): r for r in db.execute(f"SELECT {cols} FROM fusion_decisions WHERE portfolio_id=?", (primary,))}
    out = {}
    for p in db.execute("SELECT portfolio_id, kind FROM fusion_portfolios WHERE portfolio_id<>? AND kind IN ('ABLATION','FROZEN','CHALLENGER') ORDER BY portfolio_id", (primary,)):
        m = dict(kind=p["kind"], matched=0, forecast_changed=0, uncertainty_changed=0, action_changed=0, size_changed=0)
        for r in db.execute(f"SELECT {cols} FROM fusion_decisions WHERE portfolio_id=?", (p["portfolio_id"],)):
            b = base.get((r["asset"], r["slot"]))
            if b is None:
                continue
            m["matched"] += 1
            m["forecast_changed"] += int(_differs(b["p_fused"], r["p_fused"]))
            m["uncertainty_changed"] += int(_differs(b["uncertainty"], r["uncertainty"]))
            if (b["action"], b["side"], b["leverage"]) != (r["action"], r["side"], r["leverage"]):
                m["action_changed"] += 1
            elif _differs(b["margin_usd"], r["margin_usd"]):
                m["size_changed"] += 1
        out[p["portfolio_id"]] = m
    return out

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


def downsample(points, n=300):
    if len(points) <= n:
        return points
    step = len(points) / n
    return [points[int(i * step)] for i in range(n - 1)] + [points[-1]]


def run(eng, now, light=False):
    db = eng.db
    out = eng.paths.publish
    sid = stats.digest([now, db.execute("SELECT count(*) FROM fusion_decisions").fetchone()[0], db.execute("SELECT count(*) FROM fusion_position_results").fetchone()[0]])[:20]
    reports = EV.latest_reports(eng.paths.evaluator_db)
    primary = eng.meta("primary_portfolio_id", "fusion-primary")
    epoch = eng.meta("epoch_ms")
    initial = eng.proto["account"]["initial_equity_usd"]
    fresh = {}
    for r in db.execute("SELECT engine,status,asof_ms,snapshot_id,generated_ms,detail FROM fusion_input_snapshots WHERE snapshot_row IN (SELECT max(snapshot_row) FROM fusion_input_snapshots GROUP BY engine)"):
        fresh[r["engine"]] = dict(status=r["status"], read_at=iso(r["asof_ms"]), snapshot=iso(r["generated_ms"]), detail=r["detail"])
    env = lambda **data: dict(schema_version=SCHEMA, snapshot_id=sid, generated_at=iso(now), expires_at=iso(now + FRESH_MS), mode=MODE, production_activation=False, banner=BANNER, source_freshness=fresh, data=data)
    portfolios = [dict(r) for r in db.execute("SELECT * FROM fusion_portfolios")]
    names = {p["portfolio_id"]: p for p in portfolios}
    role = lambda pid: ("PRIMARY" if pid == primary else names[pid]["kind"])

    # ---- portfolios ----------------------------------------------------------
    pf_rows = []
    for p in portfolios:
        pid = p["portfolio_id"]
        acct = PF.replay(eng.sim, db, pid, p["initial_equity_usd"]) if eng.sim else None
        curve = [[r["at_ms"], r["equity_usd"]] for r in db.execute("SELECT at_ms,equity_usd FROM fusion_equity WHERE portfolio_id=? ORDER BY at_ms", (pid,))]
        rep = reports.get(("MATCHED_SINCE_START", "ALL", "ALL"))
        row = ((rep or {}).get("body", {}).get("rows", {})).get(pid, {})
        pf_rows.append(dict(portfolio_id=pid, role=role(pid), kind=p["kind"], policy_id=p["policy_id"], note=p["note"], started=iso(p["started_ms"]), initial_equity_usd=p["initial_equity_usd"],
                            equity_usd=round(acct.equity(), 4) if acct else None, cash_usd=round(acct.cash, 4) if acct else None, reserved_usd=round(sum(acct.reserved.values()), 4) if acct else None,
                            realized_usd=round(acct.realized, 4) if acct else None, roi=round((acct.equity() - p["initial_equity_usd"]) / p["initial_equity_usd"], 6) if acct else None,
                            metrics=row, curve=downsample(curve), params=_j(db.execute("SELECT params FROM fusion_policies WHERE policy_id=?", (p["policy_id"],)).fetchone()[0], {})))
    central_row = ((reports.get(("MATCHED_SINCE_START", "ALL", "ALL")) or {}).get("body", {}).get("rows", {})).get("Central")

    # ---- status / health -------------------------------------------------------------
    tasks = {r["task"]: dict(last_run=iso(r["last_finished_ms"]), status=r["last_status"], detail=r["detail"], last_success=iso(r["last_success_ms"]), completed=r["completed_runs"]) for r in db.execute("SELECT * FROM task_state")}
    last = db.execute("SELECT * FROM engine_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    res = resources.sample(eng.paths.root)
    incidents = [dict(at=iso(r["at_ms"]), kind=r["kind"], ref=r["ref"], detail=r["detail"], klass=r["klass"]) for r in db.execute("SELECT * FROM fusion_incidents ORDER BY incident_id DESC LIMIT 100")]
    recon = {}
    if eng.sim:
        for p in portfolios:
            recon[p["portfolio_id"]] = PF.reconcile(eng.sim, db, p["portfolio_id"], p["initial_equity_usd"])
    counts = dict(decisions=db.execute("SELECT count(*) FROM fusion_decisions").fetchone()[0], trades=db.execute("SELECT count(*) FROM fusion_positions").fetchone()[0],
                  settled=db.execute("SELECT count(*) FROM fusion_position_results").fetchone()[0], prospective=db.execute("SELECT count(*) FROM fusion_decisions WHERE provenance='PROSPECTIVE_SHADOW'").fetchone()[0])
    status = dict(engine=dict(software=SOFTWARE_VERSION, protocol=eng.proto["protocol"], protocol_sha=eng.proto_sha[:16], last_run=(dict(mode=last["mode"], status=last["status"], at=iso(last["finished_ms"] or last["started_ms"]), error=last["error"]) if last else None),
                              simulation_available=eng.sim is not None, simulation_error=eng.sim_error, epoch=iso(epoch), primary_portfolio=primary, previous_primary=eng.meta("previous_primary_portfolio_id")),
                  tasks=tasks, counts=counts, absolute_leverage_ceiling=MAX_LEVERAGE, operating_mode="AUTONOMOUS PAPER TRADING ONLY", real_funds=False, control_over_central=False, production_activation=False,
                  inputs=fresh, resources=res)
    health = dict(status=status, incidents=incidents, reconciliation=recon, unresolved_incidents=len([i for i in incidents if i["klass"] == "INFRASTRUCTURE"]),
                  note="Infrastructure incidents are kept apart from model-learning evidence; they never enter mistake memory as a model error.")

    # ---- decisions ---------------------------------------------------------------------
    drows = db.execute("SELECT * FROM fusion_decisions ORDER BY target_ms DESC, portfolio_id LIMIT 300").fetchall()
    usage_by = {}
    for u in db.execute("SELECT * FROM fusion_engine_usage WHERE decision_id IN (SELECT decision_id FROM fusion_decisions ORDER BY target_ms DESC LIMIT 300)"):
        usage_by.setdefault(u["decision_id"], []).append(dict(engine=u["engine"], status=u["status"], used=bool(u["used"]), fallback=u["fallback"], influence=u["influence"]))
    decisions = []
    for d in drows:
        decisions.append(dict(id=d["decision_id"], portfolio=d["portfolio_id"], role=role(d["portfolio_id"]), asset=d["asset"], slot=d["slot"], target=iso(d["target_ms"]), decided=iso(d["decided_ms"]), provenance=d["provenance"],
                              action=d["action"], side=d["side"], leverage=d["leverage"], margin_usd=d["margin_usd"], p_fused=d["p_fused"], uncertainty=d["uncertainty"], ev_usd=d["ev_usd"], regime=d["regime"], regime_fallback=d["regime_fallback"],
                              reason=d["no_trade_reason"], central_p=d["central_p"], central_decision=d["central_decision"], engines=usage_by.get(d["decision_id"], [])))
    detail = {}
    for d in drows[:MAX_DETAIL]:
        did = d["decision_id"]
        detail[f"decisions/{did}.json"] = env(id=did, portfolio=d["portfolio_id"], stages=_j(d["stages"], []), inputs=[dict(x) for x in db.execute("SELECT * FROM fusion_decision_inputs WHERE decision_id=?", (did,))],
                                               alternatives=[dict(x) for x in db.execute("SELECT * FROM fusion_alternatives WHERE decision_id=? ORDER BY leverage", (did,))], engines=usage_by.get(did, []), plan=_j(d["body"], {}).get("plan"),
                                               decision=dict(action=d["action"], side=d["side"], leverage=d["leverage"], reason=d["no_trade_reason"], p_fused=d["p_fused"], uncertainty=d["uncertainty"]))

    # ---- positions and trades -------------------------------------------------------------
    live = (eng.meta("live_positions") or {}).get("positions", {})
    live_by = {x["position_id"]: x for lst in live.values() for x in lst}
    positions = []
    for r in db.execute("SELECT p.*, d.p_fused, d.regime FROM fusion_positions p JOIN fusion_decisions d ON d.decision_id=p.decision_id WHERE NOT EXISTS(SELECT 1 FROM fusion_position_results x WHERE x.position_id=p.position_id) ORDER BY p.entry_ms DESC"):
        lv = live_by.get(r["position_id"], {})
        positions.append(dict(position_id=r["position_id"], decision_id=r["decision_id"], portfolio=r["portfolio_id"], role=role(r["portfolio_id"]), asset=r["asset"], side=r["side"], leverage=r["leverage"], margin_usd=r["margin_usd"],
                              notional_usd=r["margin_usd"] * r["leverage"], risk_budget_usd=r["risk_budget_usd"], planned_entry=iso(r["entry_ms"]), horizon=iso(r["horizon_ms"]), entry_plan=_j(r["entry_plan"]), exit_policy=_j(r["exit_policy"]),
                              thesis=_j(r["thesis"]), live=lv, entered=bool(lv.get("entry_ms")), unrealized_gross_usd=lv.get("unrealized_gross_usd")))
    trades, tdetail = [], {}
    for r in db.execute("""SELECT p.position_id,p.decision_id,p.portfolio_id,p.asset,p.side,p.leverage,p.margin_usd,p.exit_policy,p.entry_plan,p.thesis,d.target_ms,d.regime,x.* FROM fusion_positions p JOIN fusion_decisions d ON d.decision_id=p.decision_id
                           JOIN fusion_position_results x ON x.position_id=p.position_id ORDER BY d.target_ms DESC LIMIT 400"""):
        trades.append(dict(position_id=r["position_id"], decision_id=r["decision_id"], portfolio=r["portfolio_id"], role=role(r["portfolio_id"]), asset=r["asset"], side=r["side"], leverage=r["leverage"], margin_usd=r["margin_usd"], target=iso(r["target_ms"]),
                           status=r["status"], net_pnl_usd=r["net_pnl_usd"], fees_usd=r["fees_usd"], funding_usd=r["funding_usd"], entry_px=r["entry_px"], exit_px=r["exit_px"], exit_reason=r["exit_reason"], liquidated=bool(r["liquidated"]),
                           evidence=r["evidence"], regime=r["regime"], flags=_j(r["flags"], [])))
        if len(tdetail) < MAX_DETAIL:
            att = db.execute("SELECT body FROM fusion_attributions WHERE position_id=?", (r["position_id"],)).fetchone()
            cfs = [dict(kind=c["kind"], leverage=c["leverage"], net_pnl_usd=c["net_pnl_usd"], evidence=c["evidence"]) for c in db.execute("SELECT * FROM fusion_counterfactuals WHERE decision_id=?", (r["decision_id"],))]
            tdetail[f"trades/{r['position_id']}.json"] = env(position_id=r["position_id"], decision_id=r["decision_id"], thesis=_j(r["thesis"]), exit_policy=_j(r["exit_policy"]), entry_plan=_j(r["entry_plan"]),
                                                             result=_j(r["body"], {}), attribution=_j(att[0]) if att else None, counterfactuals=cfs,
                                                             replay_note="The timeline replays the recorded decision, entry fills and exit from the frozen specification and observed public prices; nothing is re-chosen with hindsight.")

    # ---- comparison -------------------------------------------------------------
    comparison = dict(windows={}, epoch=iso(epoch), note="Matched on (asset, 4h slot). Only prospective decisions that were paper-traded count towards a conclusion.")
    for w in list(eng.proto["evaluation"]["windows_hours"]) + ["MATCHED_SINCE_START"]:
        rep = reports.get((w, "ALL", "ALL"))
        comparison["windows"][w] = dict(evaluated=iso(rep["at_ms"]) if rep else None, conclusion=rep["conclusion"] if rep else "INSUFFICIENT_EVIDENCE", rows=(rep or {}).get("body", {}).get("rows", {}),
                                        comparisons=(rep or {}).get("body", {}).get("comparisons", []))
    comparison["curves"] = {p["portfolio_id"]: p["curve"] for p in pf_rows if p["role"] in ("PRIMARY", "FROZEN")}
    comparison["central_equity"] = _central_curve(eng)

    # ---- contributions ----------------------------------------------------------------
    contrib = dict(engines={}, ablations=[], members={})
    for e in ("regime", "rehabilitation", "weighting", "risk", "execution", "knowledge"):
        r = db.execute("SELECT count(*) n, sum(used) u FROM fusion_engine_usage WHERE engine=? AND decision_id IN (SELECT decision_id FROM fusion_decisions WHERE portfolio_id=?)", (e, primary)).fetchone()
        fb = {x["fallback"]: x["n"] for x in db.execute("SELECT fallback,count(*) n FROM fusion_engine_usage WHERE engine=? AND decision_id IN (SELECT decision_id FROM fusion_decisions WHERE portfolio_id=?) GROUP BY fallback", (e, primary)) if x["fallback"]}
        contrib["engines"][e] = dict(decisions=r["n"], used=r["u"] or 0, fallbacks=fb)
    mrep = reports.get(("MATCHED_SINCE_START", "ALL", "ALL"))
    for c in (mrep or {}).get("body", {}).get("comparisons", []):
        if c["subject"] == primary and c["versus"].startswith("fusion-ablation"):
            contrib["ablations"].append(dict(component=c["versus"].replace("fusion-ablation-", ""), matched=c["matched"], mean_difference=c["mean_difference"], interval=c["interval"], conclusion=c["conclusion"],
                                             meaning="positive difference = the full system earned more than the system without this component"))
    for r in db.execute("SELECT member, count(*) n, avg(weight) w, sum(1-eligible) excluded FROM fusion_decision_inputs WHERE decision_id IN (SELECT decision_id FROM fusion_decisions WHERE portfolio_id=?) GROUP BY member", (primary,)):
        contrib["members"][r["member"]] = dict(decisions=r["n"], mean_weight=round(r["w"], 4), excluded=r["excluded"])
    contrib["effects"] = _ablation_effects(db, primary)
    contrib["note"] = "Contributions are measured by removing one component at a time in a parallel paper portfolio. Interactions between components are not separable; no exact causal attribution is claimed."

    # ---- leverage ----------------------------------------------------------------------
    hist = {r["leverage"]: r["n"] for r in db.execute("SELECT leverage,count(*) n FROM fusion_decisions WHERE portfolio_id=? AND action='TRADE' GROUP BY leverage", (primary,))}
    rej = {r["rejection"]: r["n"] for r in db.execute("SELECT rejection,count(*) n FROM fusion_alternatives WHERE rejection IS NOT NULL AND decision_id IN (SELECT decision_id FROM fusion_decisions WHERE portfolio_id=?) GROUP BY rejection", (primary,))}
    latest_alts = []
    for d in db.execute("SELECT decision_id,asset,target_ms,leverage FROM fusion_decisions WHERE portfolio_id=? ORDER BY target_ms DESC, asset LIMIT 6", (primary,)):
        latest_alts.append(dict(decision_id=d["decision_id"], asset=d["asset"], target=iso(d["target_ms"]), chosen=d["leverage"],
                                alternatives=[dict(x) for x in db.execute("SELECT leverage,ev_usd,risk_usd,p_liquidation,score_usd,feasible,rejection,chosen FROM fusion_alternatives WHERE decision_id=? ORDER BY leverage", (d["decision_id"],))]))
    fx = next((c for c in (mrep or {}).get("body", {}).get("comparisons", []) if c["subject"] == primary and c["versus"] == "fusion-ablation-fixed-1x"), None)
    leverage = dict(histogram=hist, rejections=rej, latest=latest_alts, fixed_1x_comparison=fx, ceiling=MAX_LEVERAGE,
                    note="Leverage is chosen from the whole 0x..20x action space by risk-adjusted expected value. Confidence is never mapped to leverage.")

    # ---- missed opportunities ---------------------------------------------------------------
    missed = [dict(decision_id=r["decision_id"], asset=r["asset"], target=iso(r["target_ms"]), reason=r["no_trade_reason"], would_have_earned_usd=r["net_pnl_usd"], evidence=r["evidence"],
                   verdict="MISSED_PROFIT" if r["net_pnl_usd"] > 0 else "AVOIDED_LOSS") for r in db.execute("""SELECT d.decision_id,d.asset,d.target_ms,d.no_trade_reason,c.net_pnl_usd,c.evidence FROM fusion_counterfactuals c JOIN fusion_decisions d ON d.decision_id=c.decision_id
                                                                                                           WHERE c.kind='NO_TRADE_ALT' AND d.portfolio_id=? ORDER BY d.target_ms DESC LIMIT 200""", (primary,)) if r["net_pnl_usd"] is not None]
    missed_doc = dict(items=missed, missed_profit_usd=round(sum(m["would_have_earned_usd"] for m in missed if m["would_have_earned_usd"] > 0), 4), avoided_loss_usd=round(-sum(m["would_have_earned_usd"] for m in missed if m["would_have_earned_usd"] < 0), 4),
                      note="Hypothetical 1x position in the direction of the fused probability, simulated on observed prices. It is a counterfactual, not an executed trade.")

    # ---- mistakes ---------------------------------------------------------------------
    mk = dict(patterns=[dict(r) for r in db.execute("SELECT category,pattern,count(*) n,round(sum(loss_usd),4) loss FROM fusion_mistakes GROUP BY category,pattern ORDER BY n DESC LIMIT 100")],
              by_category={r["category"]: r["n"] for r in db.execute("SELECT category,count(*) n FROM fusion_mistakes GROUP BY category")},
              recent=[dict(decision_id=r["decision_id"], category=r["category"], pattern=r["pattern"], loss_usd=r["loss_usd"], at=iso(r["at_ms"]), detail=_j(r["detail"])) for r in db.execute("SELECT * FROM fusion_mistakes ORDER BY mistake_id DESC LIMIT 100")],
              categories=["DIRECTIONAL", "MARKET_CONDITION", "ENTRY", "RISK", "EXIT", "OPPORTUNITY", "INFRASTRUCTURE"], note="INFRASTRUCTURE items are evidence faults, never model-learning evidence.")

    # ---- learning ---------------------------------------------------------------------
    cands = []
    for c in db.execute("SELECT * FROM fusion_candidates ORDER BY created_ms DESC LIMIT 100"):
        evs = [dict(at=iso(e["at_ms"]), stage=e["stage"], verdict=e["verdict"], evidence=e["evidence_class"], body=_j(e["body"])) for e in db.execute("SELECT * FROM fusion_candidate_events WHERE candidate_id=? ORDER BY event_id", (c["candidate_id"],))]
        cands.append(dict(id=c["candidate_id"], policy=c["policy_id"], parent=c["parent_policy"], mutation=_j(c["mutation"]), hypothesis=c["hypothesis"], created=iso(c["created_ms"]), stage=c["stage"], status=c["status"], events=evs))
    fz = reports.get(("MATCHED_SINCE_START", "fusion-frozen-baseline", "Central"))
    pr = next((c for c in (mrep or {}).get("body", {}).get("comparisons", []) if c["subject"] == primary and c["versus"] == "fusion-frozen-baseline"), None)
    learning = dict(candidates=cands, reviews=[dict(at=iso(r["at_ms"]), subject=r["subject"], versus=r["versus"], conclusion=r["conclusion"]) for r in db.execute("SELECT * FROM fusion_reviews ORDER BY review_id DESC LIMIT 50")],
                    current_vs_original=pr, frozen_vs_central=(fz or {}).get("body"), primary=primary, previous_primary=eng.meta("previous_primary_portfolio_id"), bounds=eng.proto["learning"],
                    patterns=[dict(r) for r in db.execute("SELECT category,pattern,count(*) n FROM fusion_mistakes WHERE category!='INFRASTRUCTURE' GROUP BY category,pattern HAVING count(*)>=? ORDER BY n DESC", (eng.proto["learning"]["min_recurring_mistakes"],))],
                    safety="Candidates are clamped numeric changes to the approved policy family. No code, shell command, leverage ceiling or review requirement can be generated or relaxed.")

    # ---- verification -----------------------------------------------------------------
    ev = eng.proto["evaluation"]
    ver = dict(conclusion=(mrep or {}).get("conclusion", "INSUFFICIENT_EVIDENCE"), evaluated=iso(mrep["at_ms"]) if mrep else None,
               requirements=dict(min_matched_collecting=ev["min_matched_collecting"], min_matched_for_conclusion=ev["min_matched_for_conclusion"], min_prospective_weeks_validated=ev["min_prospective_weeks_validated"],
                                 alpha=ev["alpha"], confidence=ev["confidence"], equivalence_margin_usd=ev["equivalence_margin_usd"], multiple_testing="Holm across the comparison family"),
               comparisons=(mrep or {}).get("body", {}).get("comparisons", []), windows={w: (reports.get((w, "ALL", "ALL")) or {}).get("conclusion", "INSUFFICIENT_EVIDENCE") for w in comparison["windows"]},
               conclusions=ev["conclusions"], independence="The evaluator is a separate read-only process with its own database; Fusion's learning loop only reads its published conclusions.")

    # ---- correction integration: proposal lifecycle, per-decision effects, v2 learning, lineage origin ----------------------
    corr = _corrections(eng, db)
    docs = {"status.json": env(**status), "overview.json": env(portfolios=[{k: v for k, v in p.items() if k not in ("curve", "params")} for p in pf_rows], central=central_row, conclusion=ver["conclusion"], primary=primary, counts=counts,
                                                              latest_decisions=decisions[:12], open_positions=len(positions), epoch=iso(epoch)),
            "portfolios.json": env(portfolios=pf_rows), "comparison.json": env(**comparison), "positions.json": env(items=positions), "trades.json": env(items=trades), "decisions.json": env(items=decisions),
            "contributions.json": env(**contrib), "leverage.json": env(**leverage), "missed.json": env(**missed_doc), "mistakes.json": env(**mk), "learning.json": env(**learning), "verification.json": env(**ver), "health.json": env(**health), "corrections.json": env(**corr)}
    docs.update(_brain_docs(eng, db, now, env))
    docs.update(_reasoning_doc(eng, db, now, env))
    docs.update(detail)
    docs.update(tdetail)
    out.mkdir(parents=True, exist_ok=True)
    for name, doc in docs.items():
        _write(out / name, doc)
    for sub in ("decisions", "trades"):                      # prune detail files that fell out of the window
        keep = {Path(n).name for n in docs if n.startswith(sub + "/")}
        d = out / sub
        if d.is_dir():
            for f in d.iterdir():
                if f.suffix == ".json" and f.name not in keep:
                    f.unlink(missing_ok=True)
    _write(out / "manifest.json", env(files=sorted(docs), generation=sid))
    return f"published {len(docs)} files snapshot {sid}"


def _brain_docs(eng, db, now, env):
    """The Central Brain's learning state for the dashboard: read-only, computed from recorded rows, and never allowed to stop the rest of the publication."""
    try:
        import brain_investigation as BI
        pf = eng.meta("primary_portfolio_id", "fusion-primary")
        on = bool(eng.meta("brain_learning_enabled", False))
        return {"brain.json": env(**BI.learning_overview(db, pf, now, enabled=on, bridge_enabled=bool(eng.meta("brain_challenger_bridge_enabled", False)))),
                "brain_specialists.json": env(**BI.specialist_view(db, pf)), "brain_investigations.json": env(**BI.investigation_view(db, pf))}
    except Exception as e:
        return {"brain.json": env(status="UNAVAILABLE", reason=f"{type(e).__name__}: {str(e)[:200]}", enabled=False)}


def _reasoning_doc(eng, db, now, env):
    """Reasoning-layer status, separate from the learning documents so a fault here can never remove them."""
    try:
        import reasoning_accountability as RA
        return {"brain_reasoning.json": env(**RA.reasoning_view(db, now))}
    except Exception as e:
        return {"brain_reasoning.json": env(status="UNAVAILABLE", reason=f"{type(e).__name__}: {str(e)[:200]}", has_run=False)}


def _central_curve(eng):
    try:
        from contextlib import closing
        import central_view as cv
        with closing(cv.ro(eng.paths.central_ledger)) as ledger:
            rows = ledger.execute("select t,equity from ticks order by t").fetchall()
        pts = []
        for t, e in rows:
            try:
                pts.append([t, json.loads(e).get("Central")])
            except (ValueError, AttributeError, TypeError):
                continue
        return downsample([p for p in pts if p[1] is not None])
    except Exception:
        return []


def _corrections(eng, db):
    """Append-only correction records, read-only: proposals and their states, what each change would do to recorded decisions, learning-v2 patterns and challenger origins."""
    import correction as CR
    props = {}
    for r in db.execute("SELECT proposal_id,state,at_ms,reason,source_ref FROM fusion_proposal_events ORDER BY event_id"):
        p = props.setdefault(r["proposal_id"], dict(proposal_id=r["proposal_id"], history=[], source_ref=r["source_ref"]))
        p["history"].append(dict(state=r["state"], at=iso(r["at_ms"]), reason=r["reason"]))
        p["state"], p["reason"] = r["state"], r["reason"]
    effects = [dict(r) for r in db.execute("SELECT change_digest,classification,count(*) n FROM fusion_decision_effects GROUP BY change_digest,classification")]
    origins = [dict(candidate_id=r["candidate_id"], origin=r["origin"], proposal_id=r["proposal_id"]) for r in db.execute("SELECT * FROM fusion_candidate_origin")]
    v2 = [CR.route(p) for p in CR.patterns_v2(eng)]
    return dict(proposals=list(props.values()), decision_effects=effects, origins=origins, learning_v2=dict(version=CR.load_policy()["learning_v2"]["version"], patterns=v2),
                promotion_authorised=bool(eng.meta("correction_promotion_authorised")), note="Proposals are data. Nothing here changes an active policy; accepted proposals become bounded shadow challengers that cannot self-promote.")
