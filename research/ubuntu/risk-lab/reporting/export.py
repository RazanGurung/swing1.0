"""Versioned atomic JSON snapshots for the dashboard. The dashboard never opens a research database.

Files under ~/jev-lab/research/runtime/risk-intelligence/: status summary current-risk leverage allocation exposure portfolios drawdown comparisons learning incidents
trades .json and integration/central-risk-shadow.json; manifest.json is written last and is the commit marker. Every file carries schema_version, snapshot_id,
generated_at and expires_at. A figure that is unavailable is null with a reason, never zero. SHADOW RESEARCH ONLY."""
import json
import os

import configuration as C
import stats
from evaluation import performance as perf

SCHEMA = 1
FRESH_MS = 20 * 60_000
KEY = ("central_incumbent@1", "fixed_1x@1", "existing_adaptive@1", "adaptive_leverage@1")
RESEARCH_DEFAULT = "adaptive_leverage@1"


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
    return dict(schema_version=SCHEMA, snapshot_id=stats.digest([name, now])[:20], generated_at=iso(now), expires_at=iso(now + FRESH_MS), mode="SHADOW_ONLY",
                production_activation=False, source_freshness=freshness, data=data)


def _num(x):
    return x if isinstance(x, (int, float)) and x == x and abs(x) != float("inf") else None


# ---------------------------------------------------------------- portfolio comparison
def policy_blocks(db, proto, anchor):
    """Per policy: metrics and paired comparisons for every window, kept separate for prospective and reconstructed evidence."""
    init = proto["account"]["initial_equity_usd"]
    rv = proto["review"]
    pol = {p["policy_id"]: p for p in db.execute("SELECT * FROM risk_policies ORDER BY created_ms, policy_id")}
    rows = {pid: {"ALL": perf.settled_rows(db, pid), "PROSPECTIVE": perf.settled_rows(db, pid, "PROSPECTIVE"), "HISTORICAL_RECONSTRUCTION": perf.settled_rows(db, pid, "HISTORICAL_RECONSTRUCTION")}
            for pid in pol}
    out = []
    for pid, p in pol.items():
        st = db.execute("SELECT verdict, reason FROM policy_status WHERE policy_id=?", (pid,)).fetchone()
        decisions = db.execute("SELECT COUNT(*), SUM(action='TRADE'), SUM(provenance='PROSPECTIVE') FROM shadow_decisions WHERE policy_id=?", (pid,)).fetchone()
        entry = dict(policy_id=pid, kind=p["kind"], role=p["role"], parent=p["parent"], config=_j(p["config"], {}), created_at=iso(p["created_ms"]), provenance=p["provenance"],
                     verdict=st["verdict"] if st else None, verdict_reason=st["reason"] if st else None, decisions=decisions[0], trades=decisions[1] or 0, prospective_decisions=decisions[2] or 0,
                     windows={})
        for w in rv["windows"]:
            ww = {}
            for prov in ("PROSPECTIVE", "HISTORICAL_RECONSTRUCTION"):
                mine = perf.window_rows(rows[pid][prov], w, proto, anchor)
                m = perf.metrics(mine, init)
                m.pop("curve", None)
                block = dict(metrics=m, versus={})
                for ref in ("central_incumbent@1", "fixed_1x@1"):
                    if pid == ref or ref not in rows:
                        continue
                    theirs = perf.window_rows(rows[ref][prov], w, proto, anchor)
                    pr = perf.paired(mine, theirs, proto, f"{pid}|{ref}|{w}|{prov}")
                    pr["ci"] = list(pr["ci"]) if pr.get("ci") else None
                    block["versus"][ref] = pr
                ww[prov] = block
            entry["windows"][w] = ww
        full = perf.metrics(rows[pid]["ALL"], init)
        entry["curve"] = full.pop("curve", [])
        entry["lifetime_all"] = full
        out.append(entry)
    return out, rows


def label_for(entry, ref="central_incumbent@1"):
    life = entry["windows"]["lifetime"]
    pros = life["PROSPECTIVE"]["versus"].get(ref) or {}
    hist = life["HISTORICAL_RECONSTRUCTION"]["versus"].get(ref) or {}
    sig = pros.get("signal") if pros.get("n") else hist.get("signal")
    return perf.evidence_label(pros.get("n", 0), hist.get("n", 0), sig, entry.get("verdict") if entry.get("verdict") in ("STATISTICALLY_SUPPORTED", "NO_CONFIRMED_IMPROVEMENT", "DEGRADED", "REJECTED") else None)


def questions(entries, db, proto):
    by = {e["policy_id"]: e for e in entries}

    def cmp(q, a, b, what="net result per opportunity"):
        ea, eb = by.get(a), by.get(b)
        if ea is None or eb is None:
            return dict(question=q, answer="NOT_CONNECTED", detail=f"{a if ea is None else b} is not registered (its optional dependency is not connected)", evidence=None)
        rows_a = perf.settled_rows(db, a)
        rows_b = perf.settled_rows(db, b)
        pr = perf.paired(rows_a, rows_b, proto, f"q|{a}|{b}")
        if not pr.get("n") or pr["n"] < 10:
            return dict(question=q, answer="INSUFFICIENT_EVIDENCE", detail=f"{pr.get('n', 0)} matched opportunities; at least 10 are needed even for a preliminary reading", evidence=dict(matched_opportunities=pr.get("n", 0)))
        txt = {"POSITIVE_SIGNAL": "PRELIMINARY_POSITIVE_SIGNAL", "NEGATIVE_SIGNAL": "PRELIMINARY_NEGATIVE_SIGNAL", "NO_CLEAR_SIGNAL": "NO_CLEAR_SIGNAL"}.get(pr["signal"], "INSUFFICIENT_EVIDENCE")
        return dict(question=q, answer=txt, detail=f"{what}: {pr['mean_diff_usd']:+.2f} USD per matched opportunity ({a} minus {b}); descriptive, not confirmed unless the frozen review says so",
                    evidence=dict(matched_opportunities=pr["n"], mean_diff_usd=pr["mean_diff_usd"], ci=list(pr["ci"]) if pr.get("ci") else None, identical=pr.get("identical")))
    return [cmp("Does automatic leverage outperform fixed 1x?", "adaptive_leverage@1", "fixed_1x@1"),
            cmp("Does the new approach outperform Central's existing adaptive-v1?", "adaptive_leverage@1", "existing_adaptive@1"),
            cmp("Does dynamic margin improve net result?", "adaptive_margin@1", "adaptive_leverage@1"),
            cmp("Does BTC/ETH-aware allocation improve net result?", "capital_optimized@1", "adaptive_leverage@1"),
            cmp("Does market regime information improve leverage selection?", "regime_adjusted@1", "adaptive_leverage@1"),
            cmp("Does model agreement information improve risk decisions?", "weighting_aware@1", "adaptive_leverage@1"),
            cmp("Does drawdown protection change the net result?", "drawdown_protected@1", "adaptive_leverage@1"),
            cmp("Does the hybrid risk policy outperform Central?", "hybrid_risk@1", "central_incumbent@1")]


def conclusion(db):
    revs = db.execute("SELECT verdict FROM statistical_reviews").fetchall()
    if not revs:
        return "INSUFFICIENT_EVIDENCE"
    if any(r[0] == "STATISTICALLY_SUPPORTED" for r in revs):
        return "ADAPTIVE_RISK_IMPROVEMENT_CONFIRMED"
    return "NO_CONFIRMED_IMPROVEMENT"


# ---------------------------------------------------------------- documents
def candidate_table(db, policy_id, asset, start):
    d = db.execute("SELECT * FROM shadow_decisions WHERE policy_id=? AND asset=? AND start_ms=?", (policy_id, asset, start)).fetchone()
    if not d:
        return None
    cands = []
    for c in db.execute("SELECT * FROM leverage_candidates WHERE policy_id=? AND asset=? AND start_ms=? ORDER BY leverage", (policy_id, asset, start)):
        cands.append(dict(leverage=c["leverage"], margin_usd=c["margin_usd"], notional_usd=c["notional_usd"], eligible=bool(c["eligible"]), expected_net_usd=_num(c["expected_net_usd"]),
                          lower_bound_usd=_num(c["lower_bound_usd"]), estimated_downside_usd=_num(c["downside_usd"]), cost_usd=_num(c["cost_usd"]), funding_usd=_num(c["funding_usd"]),
                          liquidation_distance=_num(c["liquidation_distance"]), liquidation_approximate=None if c["liquidation_approximate"] is None else bool(c["liquidation_approximate"]),
                          effective_n=_num(c["effective_n"]), rejections=_j(c["rejections"], []), selected=(c["leverage"] == d["leverage"] and d["action"] == "TRADE")))
    return dict(policy_id=policy_id, asset=asset, start_ms=start, target_open=iso(start), action=d["action"], leverage=d["leverage"], margin_usd=d["margin_usd"], notional_usd=d["notional_usd"],
                maximum_feasible=d["max_feasible"], absolute_ceiling=C.MAX_LEVERAGE, risk_budget_usd=_num(d["risk_budget_usd"]), reason=d["reason"], evidence_status=d["evidence_status"],
                effective_n=_num(d["effective_n"]), provenance=d["provenance"], registered_at=iso(d["registered_ms"]), evidence_cutoff=iso(d["evidence_cutoff_ms"]),
                explanation=_j(d["explanation"], {}), candidates=cands, drawdown_state=d["drawdown_state"])


def current_doc(db, proto):
    out = {}
    for asset in C.ASSETS:
        o = db.execute("SELECT * FROM opportunities WHERE asset=? ORDER BY start_ms DESC LIMIT 1", (asset,)).fetchone()
        if not o:
            out[asset] = None
            continue
        decisions = {pid: candidate_table(db, pid, asset, o["start_ms"]) for pid in KEY}
        why = []
        d = decisions.get(RESEARCH_DEFAULT)
        if d:
            ex = d["explanation"]
            if d["leverage"] <= 1:
                if d["reason"].startswith("INSUFFICIENT_EVIDENCE"):
                    why.append(f"Insufficient independent evidence: {ex.get('evidence', {}).get('opportunities_pooled', 0)} pooled opportunities, {ex.get('evidence', {}).get('min_required')} required.")
                codes = {}
                for r in ex.get("rejected", []):
                    for code in r["codes"]:
                        codes.setdefault(code, []).append(r["leverage"])
                for code, levs in sorted(codes.items()):
                    why.append(f"{code.replace('_', ' ').capitalize()} for {min(levs)}x-{max(levs)}x.")
                if d["action"] == "NO_TRADE":
                    why.append("No leverage showed a positive evidence-based result after costs; staying out is the engine's recommendation.")
        out[asset] = dict(opportunity=dict(start_ms=o["start_ms"], target_open=iso(o["start_ms"]), side="long" if o["side"] == 1 else "short", p=o["p"], entry_px=o["entry_px"], entry_at=iso(o["entry_at_ms"]),
                                           provenance=o["provenance"], central_cap=o["central_cap"], central_leverage=o["central_leverage"], central_margin_usd=o["central_margin_usd"],
                                           central_samples=o["central_samples"], context=o["context"], equity_usd=_num(o["equity_usd"])),
                          decisions=decisions, recommendation_policy=RESEARCH_DEFAULT, why_this_leverage=why,
                          note="The recommendation is a shadow research decision. Central's own leverage is what actually ran.")
    return dict(assets=out, absolute_ceiling=C.MAX_LEVERAGE)


def leverage_doc(db, proto):
    """What the evidence says per leverage level, counting opportunities (not leverage cells), split into reconstructed and prospective."""
    out = {}
    for asset in C.ASSETS:
        rows = db.execute("SELECT x.vector, o.provenance, o.side FROM opportunity_outcomes x JOIN opportunities o ON o.asset=x.asset AND o.start_ms=x.start_ms WHERE x.asset=?", (asset,)).fetchall()
        per = {}
        for r in rows:
            for k, v in json.loads(r["vector"]).items():
                b = per.setdefault(int(k), dict(vals=[], pro=0, his=0))
                b["vals"].append(v)
                b["pro" if r["provenance"] == "PROSPECTIVE" else "his"] += 1
        out[asset] = [dict(leverage=l, opportunities=len(b["vals"]), prospective=b["pro"], reconstructed=b["his"], mean_net_usd=sum(b["vals"]) / len(b["vals"]), worst_usd=min(b["vals"]), best_usd=max(b["vals"]),
                           losing_share=sum(1 for v in b["vals"] if v < 0) / len(b["vals"])) for l, b in sorted(per.items())]
    by_policy = []
    for p in db.execute("SELECT policy_id FROM risk_policies ORDER BY created_ms, policy_id"):
        r = db.execute("SELECT d.asset, d.leverage, d.action FROM shadow_decisions d WHERE d.policy_id=?", (p["policy_id"],)).fetchall()
        tr = [x for x in r if x["action"] == "TRADE"]
        dist = {}
        for x in tr:
            dist[str(x["leverage"])] = dist.get(str(x["leverage"]), 0) + 1
        by_policy.append(dict(policy_id=p["policy_id"], decisions=len(r), trades=len(tr), no_trade=len(r) - len(tr), average_leverage=(sum(x["leverage"] for x in tr) / len(tr)) if tr else None,
                              maximum_leverage=max((x["leverage"] for x in tr), default=None), distribution=dist,
                              by_asset={a: (sum(x["leverage"] for x in tr if x["asset"] == a) / max(1, sum(1 for x in tr if x["asset"] == a))) if any(x["asset"] == a for x in tr) else None for a in C.ASSETS}))
    n = db.execute("SELECT COUNT(*) FROM opportunity_outcomes").fetchone()[0]
    return dict(by_leverage=out, by_policy=by_policy, independent_opportunities=n, absolute_ceiling=C.MAX_LEVERAGE,
                note="Each opportunity counts once however many leverage levels Central simulated for it. Figures per leverage are descriptive means of Central's own trial results.",
                limitations=["Central's trial only covers leverage up to its own feasible cap at the time, so higher leverage has fewer observations.", "Margin-scaled results are linear approximations and are flagged."])


def allocation_doc(db, proto):
    latest = db.execute("SELECT MAX(start_ms) FROM opportunities").fetchone()[0]
    rows = []
    if latest is not None:
        for a in db.execute("SELECT * FROM capital_allocations WHERE start_ms=? ORDER BY policy_id, asset", (latest,)):
            rows.append(dict(policy_id=a["policy_id"], asset=a["asset"], equity_snapshot_usd=a["equity_snapshot_usd"], available_before_usd=a["available_before_usd"], reserved_margin_usd=a["reserved_margin_usd"],
                             available_after_usd=a["available_after_usd"], committed_before_usd=a["committed_before_usd"], notional_before_usd=a["notional_before_usd"], correlation=_num(a["correlation"]),
                             correlation_source=a["correlation_source"]))
    snaps = []
    for pid in KEY:
        s = db.execute("SELECT * FROM portfolio_snapshots WHERE policy_id=? ORDER BY at_ms DESC LIMIT 1", (pid,)).fetchone()
        if s:
            snaps.append(dict(policy_id=pid, at=iso(s["at_ms"]), equity_usd=s["equity_usd"], committed_margin_usd=s["committed_margin_usd"], notional_usd=s["notional_usd"], effective_leverage=s["effective_leverage"],
                              open_positions=s["open_positions"], cash_usd=s["equity_usd"] - s["committed_margin_usd"]))
    return dict(latest_group_start=iso(latest), reservations=rows, portfolios=snaps,
                note="Margin (cash committed) and notional (exposure) are shown separately. BTC and ETH are treated as correlated; the correlation source is stated per row.")


def drawdown_doc(db, proto, entries):
    states = [dict(policy_id=r["policy_id"], at=iso(r["at_ms"]), state=r["state"], drawdown=r["drawdown"], reason=r["reason"]) for r in db.execute("SELECT * FROM drawdown_states ORDER BY at_ms DESC LIMIT 400")]
    cur = []
    for e in entries:
        s = db.execute("SELECT * FROM portfolio_snapshots WHERE policy_id=? ORDER BY at_ms DESC LIMIT 1", (e["policy_id"],)).fetchone()
        cur.append(dict(policy_id=e["policy_id"], state=s["state"] if s else None, drawdown=s["drawdown"] if s else None, peak_usd=s["peak_usd"] if s else None, equity_usd=s["equity_usd"] if s else None,
                        max_drawdown=e["lifetime_all"].get("max_drawdown"), max_drawdown_duration_ms=e["lifetime_all"].get("max_drawdown_duration_ms")))
    prot = None
    a, b = perf.settled_rows(db, "drawdown_protected@1"), perf.settled_rows(db, "adaptive_leverage@1")
    if a and b:
        kb = {(r["asset"], r["start_ms"]): r for r in b}
        pairs = [(x, kb[(x["asset"], x["start_ms"])]) for x in a if (x["asset"], x["start_ms"]) in kb]
        avoided = sum(y["pnl"] - x["pnl"] for x, y in pairs if y["pnl"] < 0 and x["pnl"] > y["pnl"])
        missed = sum(y["pnl"] - x["pnl"] for x, y in pairs if y["pnl"] > 0 and x["pnl"] < y["pnl"])
        prot = dict(matched_opportunities=len(pairs), losses_potentially_avoided_usd=-avoided if avoided else 0.0, profits_potentially_missed_usd=missed, note="Descriptive, counterfactual, drawdown_protected vs adaptive_leverage.")
    return dict(current=cur, state_changes=states, protection_effect=prot, restrictions=proto["drawdown"], note="Every state only reduces exposure. There is no martingale and no limit expansion.")


def trades_doc(db, proto, limit=120):
    out = []
    for o in db.execute("SELECT o.*, x.vector, x.done_ms, x.central_pnl, x.central_exit_reason, h.best_leverage, h.best_pnl_usd FROM opportunities o LEFT JOIN opportunity_outcomes x ON x.asset=o.asset AND x.start_ms=o.start_ms "
                        "LEFT JOIN hindsight h ON h.asset=o.asset AND h.start_ms=o.start_ms ORDER BY o.start_ms DESC, o.asset LIMIT ?", (limit,)):
        vec = {int(k): v for k, v in json.loads(o["vector"]).items()} if o["vector"] else None
        decs = []
        for d in db.execute("SELECT d.policy_id,d.leverage,d.margin_usd,d.action,d.reason,d.provenance,d.evidence_status,x.pnl_usd,x.approximate FROM shadow_decisions d LEFT JOIN decision_outcomes x ON x.policy_id=d.policy_id "
                            "AND x.asset=d.asset AND x.start_ms=d.start_ms WHERE d.asset=? AND d.start_ms=? ORDER BY d.policy_id", (o["asset"], o["start_ms"])):
            decs.append(dict(policy_id=d["policy_id"], action=d["action"], leverage=d["leverage"], margin_usd=d["margin_usd"], reason=d["reason"], provenance=d["provenance"], evidence_status=d["evidence_status"],
                             pnl_usd=_num(d["pnl_usd"]), approximate=None if d["approximate"] is None else bool(d["approximate"]), settled=d["pnl_usd"] is not None))
        out.append(dict(asset=o["asset"], start_ms=o["start_ms"], target_open=iso(o["start_ms"]), side="long" if o["side"] == 1 else "short", p=o["p"], entry_px=o["entry_px"], entry_at=iso(o["entry_at_ms"]),
                        provenance=o["provenance"], central=dict(leverage=o["central_leverage"], margin_usd=o["central_margin_usd"], cap=o["central_cap"], pnl_usd=_num(o["central_pnl"]), exit_reason=o["central_exit_reason"]),
                        leverage_curve_fixed_margin=[dict(leverage=l, pnl_usd=v) for l, v in sorted(vec.items())] if vec else None,
                        leverage_curve_fixed_notional=[dict(leverage=l, pnl_usd=v / l, approximate=True) for l, v in sorted(vec.items())] if vec else None,
                        hindsight=dict(best_leverage=o["best_leverage"], best_pnl_usd=_num(o["best_pnl_usd"]), label="HINDSIGHT_ONLY: could not have been known at entry") if o["best_leverage"] is not None else None,
                        excursions=dict(max_adverse_usd=None, max_favourable_usd=None, reason="not recorded by Central's leverage trial"), fees_funding=dict(itemised=False, reason="included in the net figures; Central does not itemise them in its trial"),
                        settled=vec is not None, decisions=decs))
    return dict(opportunities=out, truncated=len(out) >= limit, note="actual = Central's recorded outcome; PROSPECTIVE decisions were registered before entry+15min; HISTORICAL_RECONSTRUCTION decisions were computed afterwards from evidence that existed then.")


def learning_doc(db, proto, entries, qa):
    findings = [dict(id=r["finding_id"], kind=r["kind"], asset=r["asset"], finding=r["finding"], status=r["status"], refs=_j(r["refs"], {}), evidence_opportunities=r["evidence_n"], historical=r["historical_n"], prospective=r["prospective_n"],
                     recorded_at=iso(r["created_ms"])) for r in db.execute("SELECT * FROM risk_findings ORDER BY created_ms DESC, finding_id LIMIT 300")]
    flips = db.execute("SELECT COUNT(*) FROM risk_findings WHERE kind='HIGHER_LEVERAGE_REVERSED_PROFIT'").fetchone()[0]
    n = db.execute("SELECT COUNT(*) FROM opportunity_outcomes").fetchone()[0]
    mem = [dict(id=r["memory_id"], kind=r["kind"], finding=r["finding"], outcome=r["outcome"], status=r["status"], policy_id=r["policy_id"], recorded_at=iso(r["created_ms"])) for r in db.execute("SELECT * FROM research_memory ORDER BY created_ms DESC")]
    return dict(findings=findings, recurrence=dict(higher_leverage_reversed_profit=flips, settled_opportunities=n, rate=(flips / n) if n else None),
                memory=mem, questions=qa, provenance_note="A finding is only counted as learned from after a later policy acting on it is shown to do better on new independent opportunities.",
                counts=dict(opportunities=db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0], settled=n, prospective=db.execute("SELECT COUNT(*) FROM opportunities WHERE provenance='PROSPECTIVE'").fetchone()[0],
                            missed=db.execute("SELECT COUNT(*) FROM missed_opportunities").fetchone()[0]))


def publish(db, paths, now, proto, engine):
    out = paths.publish
    try:
        anchor = perf.anchor_ms(db)
        entries, _ = policy_blocks(db, proto, anchor)
        for e in entries:
            e["evidence_label"] = label_for(e)
        last = db.execute("SELECT * FROM engine_runs ORDER BY run_id DESC LIMIT 1").fetchone()
        ok = db.execute("SELECT * FROM engine_runs WHERE status='COMPLETED' ORDER BY run_id DESC LIMIT 1").fetchone()
        sh = {r["source"]: dict(status=r["status"], latest_source=iso(r["latest_source_ms"]), read_at=iso(r["at_ms"]), detail=r["detail"]) for r in db.execute("SELECT * FROM source_health")}
        res = db.execute("SELECT * FROM resource_usage ORDER BY usage_id DESC LIMIT 1").fetchone()
        n_opp = db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
        n_set = db.execute("SELECT COUNT(*) FROM opportunity_outcomes").fetchone()[0]
        reg, wt = getattr(engine, "regime", None), getattr(engine, "weight", None)
        integrations = dict(
            central_ledger=dict(status=sh.get("central_ledger", {}).get("status", "not_read"), contract="central ledger (read-only)"),
            central_code=dict(status=sh.get("central_code", {}).get("status", "not_read"), contract="margin.py / execution.py reused unmodified, hash-pinned"),
            regime=dict(status=(reg.health["status"] if reg else "not_connected"), contract="regime-v1", used_for="evidence weighting in regime_adjusted only; never raises exposure"),
            weighting=dict(status=(wt.health["status"] if wt else "not_connected"), contract="weighting-v1", used_for="reduce-only exposure scaling in weighting_aware only"),
            rehabilitation=dict(status="not_consumed", contract="rehabilitation-v1", used_for="context only (no policy consumes it yet)"),
            attribution=dict(status="not_connected", contract="attribution-v1", used_for="context only (the attribution engine is not integrated)"))
        status = dict(engine=dict(software=C.SOFTWARE_VERSION, protocol=proto["version"], mode="SHADOW_ONLY", last_attempt=iso((last["finished_ms"] or last["started_ms"]) if last else None),
                                  last_attempt_status=last["status"] if last else None, last_success=iso(ok["finished_ms"]) if ok else None,
                                  stale=bool(ok is None or now - ok["finished_ms"] > 30 * 60_000), runs_total=db.execute("SELECT COUNT(*) FROM engine_runs").fetchone()[0]),
                      tasks={r["task"]: dict(last_run=iso(r["last_finished_ms"]), status=r["last_status"]) for r in db.execute("SELECT * FROM task_state")}, sources=sh, integrations=integrations,
                      pending_settlements=n_opp - n_set, unresolved_incidents=db.execute("SELECT COUNT(*) FROM incidents WHERE resolved_ms IS NULL").fetchone()[0],
                      missed_opportunities=db.execute("SELECT COUNT(*) FROM missed_opportunities").fetchone()[0],
                      unresolved_decisions=db.execute("SELECT COUNT(*) FROM shadow_decisions d LEFT JOIN decision_outcomes x ON x.policy_id=d.policy_id AND x.asset=d.asset AND x.start_ms=d.start_ms "
                                                      "JOIN opportunity_outcomes oo ON oo.asset=d.asset AND oo.start_ms=d.start_ms WHERE x.policy_id IS NULL").fetchone()[0],
                      resource_deferrals_24h=db.execute("SELECT COUNT(*) FROM resource_usage WHERE decision LIKE 'defer%' AND at_ms>?", (now - 86_400_000,)).fetchone()[0],
                      last_resources=dict(loadavg=res["loadavg"], free_disk_mb=res["free_disk_mb"], free_mem_mb=res["free_mem_mb"], db_mb=res["db_mb"], decision=res["decision"], at=iso(res["at_ms"])) if res else None,
                      operating_mode="SHADOW RESEARCH ONLY", absolute_leverage_ceiling=C.MAX_LEVERAGE, production_activation="disabled by design (level 3)")
        qa = questions(entries, db, proto)
        summary = dict(conclusion=conclusion(db), counts=dict(opportunities=n_opp, settled=n_set, prospective=db.execute("SELECT COUNT(*) FROM opportunities WHERE provenance='PROSPECTIVE'").fetchone()[0],
                                                                  decisions=db.execute("SELECT COUNT(*) FROM shadow_decisions").fetchone()[0], policies=len(entries)),
                       headline=[dict(policy_id=e["policy_id"], role=e["role"], evidence_label=e["evidence_label"], verdict=e["verdict"], lifetime=e["lifetime_all"]) for e in entries],
                       central=next((e["lifetime_all"] for e in entries if e["policy_id"] == "central_incumbent@1"), None), questions=qa, anchor=iso(anchor),
                       note="Central's own paper portfolio is unchanged. Everything else here is shadow research; no figure is a recommendation to trade.")
        portfolios = dict(policies=entries, windows=proto["review"]["windows"], note="Prospective and reconstructed evidence are kept apart. A leaderboard position is not a proven result; see evidence_label and the frozen review.")
        comparisons = dict(reviews=[dict(id=r["review_id"], policy_id=r["policy_id"], verdict=r["verdict"], reviewed_at=iso(r["reviewed_ms"]), family_size=r["family_size"], body=_j(r["body"], {})) for r in db.execute("SELECT * FROM statistical_reviews ORDER BY reviewed_ms DESC")],
                           conclusion=summary["conclusion"], protocol=dict(version=proto["version"], review=proto["review"], hard_limits=proto["hard_limits"]),
                           promotions=[dict(policy_id=r["policy_id"], level=r["level"], decision=r["decision"], at=iso(r["decided_ms"])) for r in db.execute("SELECT * FROM promotion_decisions ORDER BY decided_ms")], levels_note="Level 3 (active paper integration) is disabled and cannot be enabled by this engine.")
        incidents = dict(incidents=[dict(kind=r["kind"], ref=r["ref"], detail=r["detail"], first_seen=iso(r["first_ms"]), last_seen=iso(r["last_ms"]), count=r["count"], resolved=iso(r["resolved_ms"])) for r in db.execute("SELECT * FROM incidents ORDER BY last_ms DESC LIMIT 200")], sources=sh)
        docs = dict(status=status, summary=summary, current=current_doc(db, proto), leverage=leverage_doc(db, proto), allocation=allocation_doc(db, proto), portfolios=portfolios,
                    drawdown=drawdown_doc(db, proto, entries), comparisons=comparisons, learning=learning_doc(db, proto, entries, qa), incidents=incidents, trades=trades_doc(db, proto))
        fresh = dict(central_ledger=sh.get("central_ledger"), anchor=iso(anchor))
        names = {"current": "current-risk", "trades": "trades"}
        for key, doc in docs.items():
            _write(out / f"{names.get(key, key)}.json", env(key, doc, now, fresh))
        integ = integration_doc(db, proto, now)
        _write(out / "integration" / "central-risk-shadow.json", env("integration", integ, now, fresh))
        manifest = dict(files=sorted([f"{names.get(k, k)}.json" for k in docs] + ["integration/central-risk-shadow.json"]), snapshot=stats.digest([now, n_opp, n_set])[:20])
        _write(out / "manifest.json", env("manifest", manifest, now, fresh))
        return dict(files=len(manifest["files"]) + 1, opportunities=n_opp, settled=n_set)
    except Exception as err:
        return dict(error=f"{type(err).__name__}: {err}"[:300], note="previous valid snapshot kept")


def integration_doc(db, proto, now):
    """The interface a future paper integration would read. It is SHADOW_ONLY and production_activation is false by construction; leverage is re-validated here."""
    items = []
    for asset in C.ASSETS:
        o = db.execute("SELECT * FROM opportunities WHERE asset=? ORDER BY start_ms DESC LIMIT 1", (asset,)).fetchone()
        d = db.execute("SELECT * FROM shadow_decisions WHERE policy_id=? AND asset=? ORDER BY start_ms DESC LIMIT 1", (RESEARCH_DEFAULT, asset)).fetchone() if o else None
        if not d:
            continue
        lev = C.check_leverage(d["leverage"])
        items.append(dict(schema_version=1, asset=asset, mode="SHADOW_ONLY", decision=("LONG" if o["side"] == 1 else "SHORT") if d["action"] == "TRADE" else "NO_TRADE", recommended_leverage=lev,
                          maximum_leverage=C.MAX_LEVERAGE, maximum_feasible_leverage=C.check_leverage(d["max_feasible"]), recommended_margin_usd=d["margin_usd"], notional_usd=d["notional_usd"],
                          risk_budget_usd=_num(d["risk_budget_usd"]), evidence_status=d["evidence_status"], policy_id=d["policy_id"], target_open=iso(o["start_ms"]), registered_at=iso(d["registered_ms"]),
                          provenance=d["provenance"], production_activation=False))
    return dict(decisions=items, note="Illustrative interface for a future, separately approved integration. Nothing reads this to place or change an order.")
