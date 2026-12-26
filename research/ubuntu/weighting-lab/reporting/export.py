"""Versioned atomic JSON snapshots for the dashboard. The dashboard never opens a research database.

Layout under ~/jev-lab/research/runtime/weighting/:
  status summary current models reliability correlations regimes policies comparisons learning incidents performance .json,
  history/<ASSET>.json, integration/central-weighting-shadow.json, manifest.json (written last = commit marker).
Every file carries schema_version, snapshot_id, generated_at, expires_at and source freshness; on any failure the previous valid
snapshot stays. No server paths, credentials or raw database contents are included."""
import json
import os

import configuration as C
from adapters import optional as optional_adapters
from evaluation import diagnostics as DG, netpaper as NP, review as R
from weighting import regimes as RG
from stats import digest

SCHEMA = 1
FRESH_MS = 20 * 60_000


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
    tmp.write_text(raw, encoding="utf-8")
    os.replace(tmp, path)


def _latest_decisions(db, policy_id, asset):
    r = db.execute("SELECT * FROM shadow_decisions WHERE policy_id=? AND asset=? ORDER BY slot DESC LIMIT 1", (policy_id, asset)).fetchone()
    if not r:
        return None
    return dict(policy_id=policy_id, asset=asset, slot=r["slot"], target_open=iso(C.B * (r["slot"] + 2)), registered_at=iso(r["registered_ms"]), evidence_cutoff=iso(r["evidence_cutoff_ms"]),
                weights=_j(r["weights"], {}), p_combined=r["p_combined"], family_p=_j(r["family_p"], {}), action=r["action"], abstain_reason=r["abstain_reason"],
                disagreement=r["disagreement"], disagreement_class=r["disagreement_class"], effective_models=r["effective_models"], concentration=r["concentration"],
                eligible=_j(r["eligible"], []), excluded=_j(r["excluded"], {}), fallback=r["fallback"], explanation=_j(r["explanation"], {}), mode=r["mode"])


def current_doc(db, proto):
    out = {}
    for asset in C.ASSETS:
        o = db.execute("SELECT * FROM observations WHERE asset=? ORDER BY slot DESC LIMIT 1", (asset,)).fetchone()
        inc = None
        if o:
            inc = dict(slot=o["slot"], target_open=iso(C.B * (o["slot"] + 2)), frozen_at=iso(o["at_ms"]), central_p=o["central_p"], central_decision=o["central_decision"],
                       central_weights=_j(o["central_weights"], {}), central_samples=_j(o["central_samples"], {}), inputs=_j(o["inputs"], {}), settled=o["y"] is not None)
        champ = db.execute("SELECT policy_id FROM champion_history WHERE level=2 ORDER BY id DESC LIMIT 1").fetchone()
        out[asset] = dict(incumbent=inc, shadow_champion=champ["policy_id"] if champ else None,
                          policies={p["policy_id"]: _latest_decisions(db, p["policy_id"], asset) for p in db.execute("SELECT policy_id FROM weighting_policies ORDER BY created_ms, policy_id")})
    return dict(assets=out, note="Shadow weights are experimental. Central's own recorded weights remain the only active ones.", production_activation=False)


def policy_rows(db, proto):
    rows = []
    for p in db.execute("SELECT * FROM weighting_policies ORDER BY created_ms, policy_id"):
        n_sd = db.execute("SELECT count(*) FROM shadow_decisions WHERE policy_id=?", (p["policy_id"],)).fetchone()[0]
        miss = db.execute("SELECT count(*) FROM missed_opportunities WHERE policy_id=?", (p["policy_id"],)).fetchone()[0]
        st = db.execute("SELECT verdict,reason,updated_ms FROM policy_status WHERE policy_id=?", (p["policy_id"],)).fetchone()
        pairs = R.paired_rows(db, p["policy_id"])
        comp = R.compare(pairs, "ip", proto) if pairs else dict(n=0, status="INSUFFICIENT_EVIDENCE")
        comp.pop("calibration_bins", None)
        rows.append(dict(id=p["policy_id"], kind=p["kind"], role=p["role"], params=_j(p["config"], {}).get("params"), created_at=iso(p["created_ms"]), hypothesis_id=p["hypothesis_id"],
                         provenance=p["provenance"], shadow_decisions=n_sd, settled=comp.get("n", 0), missed=miss, verdict=st["verdict"] if st else ("INCUMBENT" if p["role"] == "incumbent" else "BENCHMARK"),
                         verdict_reason=st["reason"] if st else None, interim=dict(comp, note="Interim descriptive figures; only a completed fixed-window review is a verdict."),
                         coverage=R.coverage(pairs) if pairs else None))
    return rows


def performance_doc(db, now):
    windows = (("last_24_hours", 1), ("last_7_days", 7), ("last_30_days", 30), ("last_90_days", 90), ("lifetime", None))

    def q(sql, args=()):
        return db.execute(sql, args).fetchone()[0] or 0

    out = {}
    for name, days in windows:
        lo = now - days * C.DAY if days else 0
        a = (lo, now)
        out[name] = dict(
            decisions_observed=q("SELECT count(*) FROM observations WHERE ingested_ms BETWEEN ? AND ?", a),
            decisions_settled=q("SELECT count(*) FROM observations WHERE scored_ms BETWEEN ? AND ?", a),
            shadow_decisions=q("SELECT count(*) FROM shadow_decisions WHERE registered_ms BETWEEN ? AND ?", a),
            missed_opportunities=q("SELECT count(*) FROM missed_opportunities WHERE recorded_ms BETWEEN ? AND ?", a),
            policies_registered=q("SELECT count(*) FROM weighting_policies WHERE role='challenger' AND created_ms BETWEEN ? AND ?", a),
            reviews_completed=q("SELECT count(*) FROM statistical_reviews WHERE reviewed_ms BETWEEN ? AND ?", a),
            policies_accepted=q("SELECT count(*) FROM statistical_reviews WHERE verdict='RESEARCH_ACCEPTED' AND reviewed_ms BETWEEN ? AND ?", a) + 0,
            experiments_failed=q("SELECT count(*) FROM statistical_reviews WHERE verdict IN ('NO_MEASURABLE_IMPROVEMENT','DEGRADED','RESEARCH_REJECTED') AND reviewed_ms BETWEEN ? AND ?", a),
            degraded_after_review=q("SELECT count(*) FROM statistical_reviews WHERE verdict='DEGRADED' AND reviewed_ms BETWEEN ? AND ?", a),
            lessons_recorded=q("SELECT count(*) FROM research_memory WHERE created_ms BETWEEN ? AND ?", a),
            failures_avoided_through_memory=q("SELECT count(*) FROM audit_events WHERE kind='memory_blocked' AND at_ms BETWEEN ? AND ?", a),
            manual_interventions=q("SELECT count(*) FROM manual_actions WHERE at_ms BETWEEN ? AND ?", a),
            by_provenance={r[0]: r[1] for r in db.execute("SELECT provenance,count(*) FROM weighting_policies WHERE role='challenger' AND created_ms BETWEEN ? AND ? GROUP BY 1", a)})
    life = out["lifetime"]
    terminal = q("SELECT count(*) FROM policy_status WHERE verdict IN ('NO_MEASURABLE_IMPROVEMENT','DEGRADED','RESEARCH_REJECTED','RESEARCH_ACCEPTED')")
    accepted = q("SELECT count(*) FROM policy_status WHERE verdict='RESEARCH_ACCEPTED'")
    degraded = q("SELECT count(*) FROM policy_status WHERE verdict='DEGRADED'")
    if accepted:
        conclusion = f"RESEARCH ACCEPTED: {accepted} weighting policy(ies) passed the frozen independent shadow review"
    elif terminal == 0:
        conclusion = "INSUFFICIENT_EVIDENCE"
    elif degraded == terminal:
        conclusion = "DYNAMIC_WEIGHTING_UNDERPERFORMING"
    else:
        conclusion = "NO_CONFIRMED_IMPROVEMENT"
    questions = [
        ("Does dynamic weighting outperform existing Central Intelligence?", "policies_accepted"), ("Does dynamic weighting outperform equal weighting?", None),
        ("Does dynamic weighting outperform individual compatible models?", None), ("Does regime-conditioned weighting provide incremental value?", None),
        ("Does recency weighting improve adaptation?", None), ("Does recency weighting increase instability?", None), ("Does diversity adjustment reduce redundant model influence?", None),
        ("Does calibration improve combined forecasts?", None), ("Does the engine identify deteriorating models early enough?", None),
        ("Does it appropriately recover confidence in improving models?", None), ("Does abstention improve overall decision quality?", None),
        ("Does dynamic weighting improve net paper performance?", None), ("Does it reduce drawdown?", None), ("Are improvements stable across BTC and ETH?", None),
        ("Are improvements stable across market regimes?", None), ("Have improvements persisted prospectively?", None),
        ("How many weighting experiments failed?", "experiments_failed"), ("What mistakes has the weighting engine learned from?", "lessons_recorded"),
        ("How much improvement occurred autonomously?", "by_provenance"), ("Is the additional computational complexity justified?", None)]
    return dict(windows=out, conclusion=conclusion,
                conclusion_note="Counting policies or experiments is activity, not improvement. A policy counts only after the fixed prospective window passed with family-adjusted significance, intact protected metrics and a better result than equal-family weighting. Dynamic weighting may legitimately fail to beat a simpler method.",
                questions=[dict(question=t, metric=k) for t, k in questions], lifetime_terminal_reviews=terminal)


def netpaper_doc(db, ext, now):
    np_ = ext["netpaper"]
    refs = db.execute("SELECT count(*) FROM netpaper_reference").fetchone()[0]
    task = db.execute("SELECT last_status,detail,last_finished_ms FROM task_state WHERE task='netpaper'").fetchone()
    base = dict(label=NP.LABEL, statistically_confirmed=False, account_usd=np_["account_usd"], reference_trades=refs,
                task=dict(status=task["last_status"] if task else "NOT_RUN", at=iso(task["last_finished_ms"]) if task else None,
                          detail=_j(task["detail"], {}) if task else {}),
                method="Every strategy is evaluated on the trades Central itself opened (same entry, margin, leverage and notional). Same direction: Central's recorded net result. Opposite direction: "
                       "settled with Central's own fee, slippage, funding and liquidation mechanics. Abstaining earns and risks nothing. The intratrade budget stop is not simulated for a counterfactual position.",
                caveats=["Descriptive and supplementary: the frozen Brier-score review alone decides verdicts.", "Counterfactual positions use Central's entry; they are not independent paper accounts.",
                         "Slots whose reference position ended by a risk stop or liquidation cannot reconstruct an opposite-side exit and are excluded for opposite-side strategies."])
    if not refs:
        why = (task["last_status"] if task else "NOT_RUN")
        return dict(base, status="NO_REFERENCE_TRADES" if why in ("NO_REFERENCE_TRADES", "NOT_RUN", "OK") else why, strategies=[], comparisons={},
                    answer="INSUFFICIENT_EVIDENCE", answer_note="Central has no closed paper trade recorded for the weighting engine to use as a reference yet.")
    strategies = NP.strategy_ids(db)
    summaries = NP.summarize(db, ext, strategies)
    comp = NP.comparisons(db, ext, summaries)
    enough = [k for k, v in comp.items() if v["vs_central"]["signal"] != "TOO_FEW_TRADES"]
    better = [k for k, v in comp.items() if v["vs_central"]["signal"] == "POSITIVE_SIGNAL" and v["vs_equal_family"]["signal"] != "NEGATIVE_SIGNAL"
              and (not v["vs_best_member"] or v["vs_best_member"]["signal"] != "NEGATIVE_SIGNAL")]
    if not enough:
        answer, note = "INSUFFICIENT_EVIDENCE", "Too few paired trades yet for even a preliminary interval."
    elif better:
        answer, note = "PRELIMINARY_POSITIVE_SIGNAL", "At least one policy shows a positive paired net ROI signal against Central without losing to equal weighting or the best single model. Preliminary, not confirmed."
    else:
        answer, note = "NO_PRELIMINARY_NET_ROI_ADVANTAGE", "No dynamic policy shows a clear net ROI advantage over Central, equal weighting and the individual models."
    roles = {r["policy_id"]: r["role"] for r in db.execute("SELECT policy_id, role FROM weighting_policies")}
    groups = dict(central=[NP.CENTRAL], equal_weighting=[p for p in ("equal_member@1", "equal_family@1") if p in roles], individual_models=[f"member:{m}" for m in C.MEMBERS],
                  dynamic_policies=[p for p, r in roles.items() if r == "challenger"], incumbent_replica=[p for p, r in roles.items() if r == "incumbent"])
    return dict(base, status="OK" if (task and task["last_status"] == "OK") else (task["last_status"] if task else "NOT_RUN"), strategies=summaries, groups=groups, comparisons=comp,
                answer=answer, answer_note=note)


def regimes_doc(db, proto, ext, optional, loaded):
    info = optional["regime"]
    n_rows = db.execute("SELECT count(*) FROM observation_regimes").fetchone()[0]
    pols = [r["policy_id"] for r in db.execute("SELECT policy_id FROM weighting_policies WHERE kind='regime_conditioned' ORDER BY policy_id")]
    if info["status"] != "available" and not n_rows:
        return dict(status="NOT_CONNECTED", detail=info["detail"], integration=info, policies=pols, matrix={}, contract="regime-v1",
                    note="Regime-conditioned weighting is implemented against a versioned optional contract. Until Market Regime Intelligence publishes labels, no regime weights are shown or simulated.")
    return dict(status="CONNECTED" if info["status"] == "available" else "PARTIAL_" + info["status"].upper(), detail=info["detail"], integration=info, policies=pols, contract="regime-v1",
                taxonomy=loaded["regime"].taxonomy, labelled_observations=n_rows,
                provenance=dict(db.execute("SELECT provenance, count(*) FROM observation_regimes GROUP BY 1").fetchall()),
                matrix=RG.matrix(db, proto, ext["regime"]["min_regime_settled"]),
                note="Skill is measured per regime from labels frozen at decision time. Cells with too few settled observations stay unavailable; they are not zero.")


def integrations_doc(optional, loaded):
    return dict(integrations=optional, rehabilitation_models=[dict(asset=a, member=m, **{k: v for k, v in e.items() if k != "source_id"}, source_id=e["source_id"]) for (a, m), e in sorted(loaded["rehabilitation"]["by_member"].items())],
                attribution_findings=loaded["attribution"]["findings"][:200],
                note="Contracts regime-v1, rehabilitation-v1 and attribution-v1 are read-only and optional. Sibling output is context or a policy input where stated, and never changes a weight on its own authority.")


def publish(db, paths, now, proto, source_health, optional, ext=None, loaded=None):
    out = paths.publish
    ext = ext or C.load_extensions()[0]
    loaded = loaded or optional_adapters.load_all(paths, now)
    try:
        counts = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("observations", "shadow_decisions", "missed_opportunities", "weighting_policies", "statistical_reviews", "research_memory")}
        settled = db.execute("SELECT count(*) FROM observations WHERE y IS NOT NULL").fetchone()[0]
        last = db.execute("SELECT * FROM engine_runs ORDER BY run_id DESC LIMIT 1").fetchone()
        ok = db.execute("SELECT * FROM engine_runs WHERE status='COMPLETED' ORDER BY run_id DESC LIMIT 1").fetchone()
        tick = 5 * 60_000
        sh = {r["source"]: dict(status=r["status"], latest_source=iso(r["latest_source_ms"]), read_at=iso(r["at_ms"]), detail=r["detail"]) for r in db.execute("SELECT * FROM source_health")}
        res = db.execute("SELECT * FROM resource_usage ORDER BY usage_id DESC LIMIT 1").fetchone()
        status = dict(engine=dict(software=C.SOFTWARE_VERSION, protocol=proto["version"], last_attempt=iso((last["finished_ms"] or last["started_ms"]) if last else None),
                                  last_attempt_status=last["status"] if last else None, last_success=iso(ok["finished_ms"]) if ok else None,
                                  next_expected=dict(at=iso((now // tick + 1) * tick), derived_from="timer calendar every 5 minutes (derived, not read from systemd)"),
                                  stale=bool(ok is None or now - ok["finished_ms"] > 30 * 60_000), runs_total=db.execute("SELECT count(*) FROM engine_runs").fetchone()[0]),
                      tasks={r["task"]: dict(last_run=iso(r["last_finished_ms"]), status=r["last_status"]) for r in db.execute("SELECT * FROM task_state")},
                      sources=sh, optional_integrations=optional, counts=counts, settled_decisions=settled,
                      unresolved_incidents=db.execute("SELECT count(*) FROM incidents WHERE resolved_ms IS NULL").fetchone()[0],
                      pending_settlements=db.execute("SELECT count(*) FROM observations WHERE y IS NULL").fetchone()[0],
                      resource_deferrals_24h=db.execute("SELECT count(*) FROM resource_usage WHERE decision LIKE 'defer%' AND at_ms>?", (now - C.DAY,)).fetchone()[0],
                      last_resources=dict(loadavg=res["loadavg"], free_disk_mb=res["free_disk_mb"], free_mem_mb=res["free_mem_mb"], db_mb=res["db_mb"], decision=res["decision"], at=iso(res["at_ms"])) if res else None,
                      production_activation="disabled by design (level 3)", mode="SHADOW_ONLY")
        pols = policy_rows(db, proto)
        perf = performance_doc(db, now)
        reliability = {}
        for asset in C.ASSETS:
            rows = db.execute("SELECT member,version,window,body FROM reliability WHERE asset=? AND computed_ms=(SELECT max(computed_ms) FROM reliability WHERE asset=?)", (asset, asset)).fetchall()
            reliability[asset] = [dict(member=r["member"], version=r["version"], window=r["window"], **_j(r["body"], {})) for r in rows]
        corr = {a: (_j(db.execute("SELECT body FROM correlations WHERE asset=? ORDER BY computed_ms DESC LIMIT 1", (a,)).fetchone()[0]) if db.execute("SELECT 1 FROM correlations WHERE asset=?", (a,)).fetchone() else None) for a in C.ASSETS}
        det = {a: {r["member"]: dict(state=r["state"], detail=_j(r["detail"]), at=iso(r["computed_ms"])) for r in db.execute(
            "SELECT * FROM deterioration WHERE asset=? AND computed_ms=(SELECT max(computed_ms) FROM deterioration WHERE asset=?)", (a, a))} for a in C.ASSETS}
        members = [dict(id=m, family=v["family"], source=v["source"], category=v["category"], target=C.TARGET) for m, v in C.MEMBERS.items()]
        learning = dict(entries=[dict(id=r["memory_id"], kind=r["kind"], finding=r["finding"], outcome=r["outcome"], evidence_n=r["evidence_n"], status=r["status"], policy_id=r["policy_id"],
                                      recorded_at=iso(r["created_ms"]), reconsidered=r["reconsidered_reason"]) for r in db.execute("SELECT * FROM research_memory ORDER BY created_ms DESC")],
                        note="Findings are generated from recorded review figures; nothing is inferred beyond them.")
        incidents = dict(incidents=[dict(kind=r["kind"], ref=r["ref"], detail=r["detail"], first_seen=iso(r["first_ms"]), last_seen=iso(r["last_ms"]), count=r["count"], resolved=iso(r["resolved_ms"]))
                                    for r in db.execute("SELECT * FROM incidents ORDER BY last_ms DESC LIMIT 200")], sources=sh)
        backtests = [dict(policy_id=r["policy_id"], computed_at=iso(r["computed_ms"]), provenance=r["provenance"], **_j(r["result"], {})) for r in db.execute(
            "SELECT * FROM backtests WHERE computed_ms=(SELECT max(computed_ms) FROM backtests b WHERE b.policy_id=backtests.policy_id) ORDER BY policy_id")]
        reviews = [dict(id=r["review_id"], policy_id=r["policy_id"], verdict=r["verdict"], reviewed_at=iso(r["reviewed_ms"]), family_size=r["family_size"], **(_j(r["body"], {}).get("summary") and dict(summary=_j(r["body"], {})["summary"], reason=_j(r["body"], {}).get("reason")) or {}))
                   for r in db.execute("SELECT * FROM statistical_reviews ORDER BY reviewed_ms DESC")]
        np_doc = netpaper_doc(db, ext, now)
        comparisons = dict(policies=pols, historical_reconstruction=backtests, reviews=reviews,
                           financial=dict(status=np_doc["status"], detail="Net paper performance is reported separately (supplementary; the frozen Brier review alone decides verdicts)."))
        diag = DG.build(db, proto, ext)
        regime_doc = regimes_doc(db, proto, ext, optional, loaded)
        integ_doc = integrations_doc(optional, loaded)
        sid = digest([now, counts, len(pols)])[:16]
        fresh = {k: dict(status=v["status"], latest_source=v["latest_source"]) for k, v in sh.items()}
        env = lambda **kw: dict(schema_version=SCHEMA, snapshot_id=sid, generated_at=iso(now), expires_at=iso(now + FRESH_MS), source_freshness=fresh, **kw)
        docs = {"status.json": env(data=status), "summary.json": env(data=dict(conclusion=perf["conclusion"], counts=counts, settled_decisions=settled, policies=len(pols),
                                                                               accepted=sum(1 for p in pols if p["verdict"] == "RESEARCH_ACCEPTED"), mode="SHADOW_ONLY", engine=status["engine"])),
                "current.json": env(data=current_doc(db, proto)), "models.json": env(items=members), "reliability.json": env(data=dict(assets=reliability, deterioration=det)),
                "correlations.json": env(data=dict(assets=corr)), "regimes.json": env(data=regime_doc),
                "diagnostics.json": env(data=diag), "netpaper.json": env(data=np_doc), "integrations.json": env(data=integ_doc),
                "policies.json": env(items=pols), "comparisons.json": env(data=comparisons), "learning.json": env(data=learning), "incidents.json": env(data=incidents),
                "performance.json": env(data=perf)}
        hist = {}
        for asset in C.ASSETS:
            rows = db.execute("SELECT policy_id,slot,weights,p_combined,action FROM shadow_decisions WHERE asset=? AND slot>(SELECT coalesce(max(slot),0)-500 FROM shadow_decisions WHERE asset=?) ORDER BY slot", (asset, asset)).fetchall()
            hist[f"history/{asset}.json"] = env(data=dict(asset=asset, provenance="PROSPECTIVE_SHADOW", points=[dict(policy=r["policy_id"], slot=r["slot"], weights=_j(r["weights"], {}), p=r["p_combined"], action=r["action"]) for r in rows],
                                                          note="Prospective shadow decisions only; historical reconstruction is reported separately and never mixed in."))
        champ = db.execute("SELECT policy_id,at_ms FROM champion_history WHERE level=2 ORDER BY id DESC LIMIT 1").fetchone()
        integ = {}
        if champ:
            for asset in C.ASSETS:
                d = _latest_decisions(db, champ["policy_id"], asset)
                if d and d["p_combined"] is not None:
                    integ[asset] = dict(schema_version=1, asset=asset, forecast_horizon="4h", policy_id=champ["policy_id"], mode="SHADOW_ONLY", weights=d["weights"],
                                        combined_probability=d["p_combined"], evidence_status="PROSPECTIVE_TESTING", fallback_required=bool(d["fallback"]), production_activation=False,
                                        decision_identity=f"{asset}:{d['slot']}", expires_at=iso(now + 4 * 60 * 60_000))
        hist["integration/central-weighting-shadow.json"] = env(data=dict(champion=champ["policy_id"] if champ else None, entries=integ, production_activation=False,
                                                                           note="No shadow champion exists until a policy passes the frozen independent review." if not champ else "Read-only interface; Central does not consume it."))
        allfiles = {**docs, **hist}
        for name, doc in allfiles.items():
            _write(out / name, doc)
        _write(out / "manifest.json", env(data=dict(files=sorted(allfiles), protocol=proto["version"])))
        return f"published {len(allfiles)} files snapshot {sid}"
    except Exception as err:
        return f"export failed, previous snapshot retained: {type(err).__name__}: {err}"
