"""Versioned, atomic JSON snapshots for the dashboard. The dashboard never opens a research database.

Layout (all under ~/jev-lab/research/runtime/rehabilitation/):
  status.json summary.json models.json candidates.json learning.json incidents.json performance.json models/<model-id>.json
Every file carries schema_version, snapshot_id, generated_at and source freshness. Files are written to a temporary name,
validated, then renamed; on any failure the previously published valid snapshot stays in place. No server paths, credentials or
raw database contents are included."""
import json
import os
import re
from pathlib import Path

import configuration as C
from reporting import performance
from stats import digest

SCHEMA = 1
SAFE = re.compile(r"[^a-zA-Z0-9_.-]")


def iso(ms):
    if ms is None:
        return None
    import datetime
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _j(x, default=None):
    try:
        return json.loads(x) if x else default
    except (TypeError, ValueError):
        return default


def latest_assessments(db):
    return {r["model_id"]: r for r in db.execute("""SELECT a.* FROM eligibility_assessments a JOIN
        (SELECT model_id, max(assessment_id) m FROM eligibility_assessments GROUP BY model_id) x ON a.assessment_id=x.m""")}


def model_rows(db, now):
    assess = latest_assessments(db)
    out = []
    for m in db.execute("SELECT * FROM models ORDER BY model_id"):
        a = assess.get(m["model_id"])
        ev = _j(a["evidence"], {}) if a else {}
        cyc = db.execute("SELECT * FROM rehabilitation_cycles WHERE model_id=? ORDER BY started_ms DESC LIMIT 1", (m["model_id"],)).fetchone()
        cands = db.execute("SELECT candidate_id,strategy,verdict,status FROM candidates WHERE model_id=?", (m["model_id"],)).fetchall()
        diags = db.execute("SELECT code,evidence_status FROM diagnoses WHERE model_id=? ORDER BY created_ms DESC LIMIT 5", (m["model_id"],)).fetchall()
        best = db.execute("""SELECT c.candidate_id, json_extract(r.body,'$.summary.gain') g FROM candidates c JOIN statistical_reviews r
            ON r.candidate_id=c.candidate_id WHERE c.model_id=? ORDER BY g DESC LIMIT 1""", (m["model_id"],)).fetchone()
        out.append(dict(
            id=m["model_id"], family=m["family"], asset=m["asset"], source=m["source"], label=m["label"], registry_id=m["registry_id"],
            version=a["version"] if a else None, classification=a["classification"] if a else "UNKNOWN",
            base_classification=ev.get("base_classification"), reason=a["reason"] if a else "not yet assessed",
            assessed_at=iso(a["assessed_ms"]) if a else None, evidence_mode=ev.get("evidence_mode"),
            labeled=ev.get("labeled"), skill_vs_baseline=ev.get("skill_vs_baseline"), skill_interval=ev.get("skill_ci"),
            recent_skill=ev.get("recent_skill"), existing_decision=ev.get("existing_decision"), existing_verdict=ev.get("existing_verdict"),
            stage=(cyc["stage"] if cyc else None), cycle_id=cyc["cycle_id"] if cyc else None, cycle_status=cyc["status"] if cyc else None,
            cycle_outcome=cyc["outcome"] if cyc else None, candidates=len(cands),
            candidate_verdicts=sorted({c["verdict"] for c in cands}), diagnoses=[dict(code=d["code"], evidence=d["evidence_status"]) for d in diags],
            improvement=dict(best_candidate=best["candidate_id"], paired_brier_gain=best["g"]) if best and best["g"] is not None else None,
            waiting_for=_waiting(db, m["model_id"], a, ev, cyc)))
    return out


def _waiting(db, model_id, a, ev, cyc):
    if not a:
        return None
    cls = a["classification"]
    if cls == C.INSUFFICIENT_EVIDENCE:
        return dict(reason="more labeled forward opportunities", have=ev.get("labeled"), need=200)
    if cls == C.WAITING_FOR_DATA:
        return dict(reason=a["reason"])
    if cyc and cyc["stage"] == "SHADOW_TEST":
        c = db.execute("SELECT candidate_id,shadow_start_ms FROM candidates WHERE cycle_id=? AND status='SHADOW' LIMIT 1", (cyc["cycle_id"],)).fetchone()
        if c:
            from shadow import shadow
            p = shadow.progress(db, c["candidate_id"], c["shadow_start_ms"], json.loads(db.execute(
                "SELECT body FROM validation_protocols ORDER BY frozen_ms DESC LIMIT 1").fetchone()[0]), 0)
            return dict(reason="fixed prospective review window", complete_blocks=p["complete_blocks"], required_blocks=p["required_blocks"],
                        review_due=iso(p["review_due_ms"]))
    return None


def candidate_rows(db, now, proto):
    from shadow import shadow
    out = []
    for c in db.execute("SELECT * FROM candidates ORDER BY created_ms DESC"):
        h = db.execute("SELECT * FROM improvement_hypotheses WHERE hypothesis_id=?", (c["hypothesis_id"],)).fetchone()
        hist = db.execute("SELECT result,passed,at_ms FROM historical_backtests WHERE candidate_id=? AND period='screen'", (c["candidate_id"],)).fetchone()
        wfr = db.execute("SELECT result FROM walk_forward_results WHERE candidate_id=? AND fold=-1", (c["candidate_id"],)).fetchone()
        rev = db.execute("SELECT review_id,body,verdict,reviewed_ms FROM statistical_reviews WHERE candidate_id=?", (c["candidate_id"],)).fetchone()
        sh = shadow.progress(db, c["candidate_id"], c["shadow_start_ms"], proto, now) if c["shadow_start_ms"] else None
        histr = _j(hist["result"], {}) if hist else {}
        out.append(dict(
            id=c["candidate_id"], model_id=c["model_id"], parent_version=c["parent_version"], cycle_id=c["cycle_id"], strategy=c["strategy"],
            config=_j(c["config"]), created_at=iso(c["created_ms"]), training_cutoff=iso(c["training_cutoff_ms"]), seed=c["seed"],
            software=c["software"], data_dependencies=_j(c["data_dependencies"]), provenance=c["provenance"], status=c["status"],
            verdict=c["verdict"], verdict_reason=c["verdict_reason"], family_size=c["family_size"],
            lineage=dict(parent=f"{c['model_id']}@v{c['parent_version']}", sibling_index=db.execute(
                "SELECT sibling_index FROM candidate_lineage WHERE candidate_id=?", (c["candidate_id"],)).fetchone()[0]),
            hypothesis=dict(id=h["hypothesis_id"], weakness=h["weakness"], expected=h["expected"], primary_metric=h["primary_metric"],
                            secondary_metrics=_j(h["secondary_metrics"]), invalidation=_j(h["invalidation"]), required_n=h["required_n"],
                            protocol=h["protocol"], created_at=iso(h["created_ms"])) if h else None,
            historical=dict(passed=bool(hist["passed"]), periods=histr.get("periods"), holdout=histr.get("holdout"), reasons=histr.get("reasons"),
                            note="historical reconstruction; not prospective evidence") if hist else None,
            walk_forward=_j(wfr["result"]) if wfr else None, shadow=sh,
            review=dict(id=rev["review_id"], verdict=rev["verdict"], reviewed_at=iso(rev["reviewed_ms"]), **_j(rev["body"], {})) if rev else None))
    return out


def summary(db, now, status, models):
    counts = {}
    for m in models:
        counts[m["classification"]] = counts.get(m["classification"], 0) + 1
    q = lambda sql, a=(): db.execute(sql, a).fetchone()[0] or 0
    return dict(
        monitored_models=len(models), by_classification=counts,
        healthy=counts.get(C.HEALTHY, 0), underperforming=counts.get(C.UNDERPERFORMING, 0), rejected=counts.get(C.REJECTED, 0),
        eligible=counts.get(C.REHABILITATION_ELIGIBLE, 0), in_progress=counts.get(C.REHABILITATION_IN_PROGRESS, 0),
        awaiting_evidence=counts.get(C.INSUFFICIENT_EVIDENCE, 0) + counts.get(C.WAITING_FOR_DATA, 0), blocked=counts.get(C.BLOCKED, 0),
        unsupported=counts.get(C.UNSUPPORTED, 0),
        hypotheses=q("SELECT count(*) FROM improvement_hypotheses"), candidates_generated=q("SELECT count(*) FROM candidates"),
        historical_tests_completed=q("SELECT count(*) FROM historical_backtests WHERE period='screen'"),
        walk_forward_completed=q("SELECT count(*) FROM walk_forward_results WHERE fold=-1"),
        in_shadow=q("SELECT count(*) FROM candidates WHERE status='SHADOW'"),
        successful=q("SELECT count(*) FROM candidates WHERE verdict=?", (C.V_SUCCESS,)),
        failed=q("SELECT count(*) FROM candidates WHERE verdict IN (?,?,?,?,?,?)",
                 (C.V_HIST_FAILED, C.V_WF_FAILED, C.V_REJECTED, C.V_NO_IMPROVEMENT, C.V_DEGRADED, C.V_INCONCLUSIVE)),
        shadow_predictions=q("SELECT count(*) FROM shadow_predictions"), missed_opportunities=q("SELECT count(*) FROM missed_opportunities"),
        open_cycles=q("SELECT count(*) FROM rehabilitation_cycles WHERE stage<>'CLOSED'"), engine=status["engine"],
        conclusion=performance.build(db, now)["conclusion"])


def _mri_health():
    try:
        from diagnostics import mri
        return dict(mri.HEALTH)
    except Exception:  # noqa: BLE001
        return dict(status="not_connected", detail="reader unavailable")


def status_doc(db, paths, now, proto, sources):
    last = db.execute("SELECT * FROM engine_runs ORDER BY run_id DESC LIMIT 1").fetchone()
    ok = db.execute("SELECT * FROM engine_runs WHERE status='COMPLETED' ORDER BY run_id DESC LIMIT 1").fetchone()
    tasks = {r["task"]: dict(last_run=iso(r["last_finished_ms"]), status=r["last_status"]) for r in db.execute(
        "SELECT * FROM task_state WHERE task NOT LIKE 'refit:%'")}
    res = db.execute("SELECT * FROM resource_usage ORDER BY usage_id DESC LIMIT 1").fetchone()
    deferred = db.execute("SELECT count(*) FROM resource_usage WHERE decision LIKE 'defer%' AND at_ms>?", (now - C.DAY,)).fetchone()[0]
    cur = db.execute("SELECT cycle_id,model_id,stage,status,failure_reason FROM rehabilitation_cycles WHERE stage<>'CLOSED' ORDER BY started_ms").fetchall()
    inc = db.execute("SELECT count(*) FROM incidents WHERE resolved_ms IS NULL").fetchone()[0]
    tick = 5 * 60_000
    return dict(
        engine=dict(software=C.SOFTWARE_VERSION, protocol=proto["version"],
                    last_attempt=iso(last["finished_ms"] or last["started_ms"]) if last else None, last_attempt_status=last["status"] if last else None,
                    last_success=iso(ok["finished_ms"]) if ok else None,
                    next_expected=dict(at=iso((now // tick + 1) * tick), derived_from="timer calendar *:0/5 (derived, not read from systemd)"),
                    stale=bool(ok is None or now - ok["finished_ms"] > 30 * 60_000),
                    runs_total=db.execute("SELECT count(*) FROM engine_runs").fetchone()[0]),
        tasks=tasks, sources=sources, unresolved_incidents=inc, resource_deferrals_24h=deferred,
        last_resources=dict(loadavg=res["loadavg"], free_disk_mb=res["free_disk_mb"], free_mem_mb=res["free_mem_mb"], db_mb=res["db_mb"],
                            decision=res["decision"], at=iso(res["at_ms"])) if res else None,
        queue=dict(open_cycles=len(cur), cycles=[dict(cycle=r["cycle_id"], model=r["model_id"], stage=r["stage"], status=r["status"],
                                                       reason=r["failure_reason"]) for r in cur],
                   current_experiment=next((dict(cycle=r["cycle_id"], model=r["model_id"], stage=r["stage"]) for r in cur
                                            if r["status"] in ("RUNNING", "PENDING")), None)),
        integrations=dict(market_regime=dict(status=_mri_health()["status"], contract="regime-v1", labelled_observations=_mri_health().get("labelled_observations"), taxonomy=_mri_health().get("taxonomy"),
                                             detail=_mri_health().get("detail"), used_for="two optional diagnostic dimensions (mri_regime, mri_transition); never required")),
        production_activation="disabled by protocol (level 3)")


def learning_doc(db, now=None):
    mem = [dict(id=r["memory_id"], family=r["family"], asset=r["asset"], weakness=r["weakness"], intervention=r["intervention"],
                regime=r["regime"], outcome=r["outcome"], evidence_n=r["evidence_n"], conclusion=r["conclusion"], status=r["status"],
                candidate_id=r["candidate_id"], model_id=r["model_id"], recorded_at=iso(r["created_ms"]),
                reconsidered=r["reconsidered_reason"]) for r in db.execute("SELECT * FROM research_memory ORDER BY created_ms DESC")]
    groups = {}
    for m in mem:
        groups.setdefault(m["status"], []).append(m)
    from evolution import report as correction_report, feedback as feedback_mod
    return dict(entries=mem, specialist_feedback=feedback_mod.status(db), by_status={k: len(v) for k, v in groups.items()},
                correction=correction_report.correction_doc(db, now or 0, iso),
                note="Every conclusion is generated from recorded experiment figures; proposed explanations are not shown as discoveries.")


def incidents_doc(db, sources):
    rows = [dict(kind=r["kind"], ref=r["ref"], detail=r["detail"], first_seen=iso(r["first_ms"]), last_seen=iso(r["last_ms"]), count=r["count"],
                 resolved=iso(r["resolved_ms"])) for r in db.execute("SELECT * FROM incidents ORDER BY last_ms DESC LIMIT 200")]
    return dict(incidents=rows, sources=sources)


def model_detail(db, now, proto, model, candidates):
    mid = model["id"]
    hist = [dict(at=iso(r["assessed_ms"]), version=r["version"], classification=r["classification"], reason=r["reason"])
            for r in db.execute("SELECT * FROM eligibility_assessments WHERE model_id=? ORDER BY assessed_ms DESC LIMIT 50", (mid,))]
    diags = [dict(id=r["diagnosis_id"], code=r["code"], evidence_status=r["evidence_status"], claim_type=r["claim_type"],
                  affected_regime=r["affected_regime"], sample_size=r["sample_size"], measured=_j(r["measured"]),
                  proposed_interventions=_j(r["interventions"]), version=r["version"], created_at=iso(r["created_ms"]))
             for r in db.execute("SELECT * FROM diagnoses WHERE model_id=? ORDER BY created_ms DESC", (mid,))]
    mine = [c for c in candidates if c["model_id"] == mid]
    timeline = [dict(at=iso(r["at_ms"]), kind=r["kind"], ref=r["ref"], detail=r["detail"], provenance=r["provenance"])
                for r in db.execute("""SELECT * FROM audit_events WHERE ref IN (SELECT cycle_id FROM rehabilitation_cycles WHERE model_id=?
                    UNION SELECT candidate_id FROM candidates WHERE model_id=?) ORDER BY at_ms DESC LIMIT 200""", (mid, mid))]
    comparisons = []
    for c in mine:
        r = c.get("review")
        if r and r.get("summary"):
            s = r["summary"]
            comparisons.append(dict(candidate=c["id"], observations=s.get("n"), metrics=[
                dict(metric="Brier score", better="lower", original=s.get("brier_parent"), candidate=s.get("brier_candidate"),
                     difference=None if s.get("brier_parent") is None else s["brier_candidate"] - s["brier_parent"]),
                dict(metric="Log loss (paired gain)", better="higher", original=None, candidate=None, difference=s.get("logloss_gain")),
                dict(metric="Mean signed error (bias)", better="closer to 0", original=s.get("bias_parent"), candidate=s.get("bias_candidate"),
                     difference=None),
                dict(metric="Prediction coverage", better="higher", original=1.0, candidate=s.get("coverage"), difference=None),
                dict(metric="Net paper result", better="higher", original=((s.get("financial") or {}).get("parent") or {}).get("net"),
                     candidate=((s.get("financial") or {}).get("candidate") or {}).get("net"), difference=None),
                dict(metric="Maximum drawdown", better="lower", original=((s.get("financial") or {}).get("parent") or {}).get("max_drawdown"),
                     candidate=((s.get("financial") or {}).get("candidate") or {}).get("max_drawdown"), difference=None)],
                evidence="prospective shadow review"))
    return dict(model=model, assessment_history=hist, diagnoses=diags, candidates=mine, comparisons=comparisons, timeline=timeline,
                lineage=[dict(candidate=c["id"], parent=c["lineage"]["parent"], strategy=c["strategy"], verdict=c["verdict"]) for c in mine],
                lifetime=dict(candidates=len(mine), accepted=sum(c["verdict"] == C.V_SUCCESS for c in mine)))


def _write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
    json.loads(raw)  # validate before replacing the last good file
    tmp.write_text(raw, encoding="utf-8")
    os.replace(tmp, path)


def publish(db, paths, now, proto, sources):
    """Publish a consistent snapshot. Returns a short status string; failures keep the previous snapshot."""
    out = paths.publish
    try:
        status = status_doc(db, paths, now, proto, sources)
        models = model_rows(db, now)
        cands = candidate_rows(db, now, proto)
        learning = learning_doc(db, now)
        perf = performance.build(db, now)
        perf["questions"] = [dict(question=q, metric=k) for q, k in performance.QUESTIONS]
        summ = summary(db, now, status, models)
        sid = digest([now, len(models), len(cands), status["engine"]["runs_total"]])[:16]
        fresh = {n: dict(status=s.get("status"), latest_source=iso(s.get("latest_source_ms")), read_at=iso(s.get("at"))) for n, s in sources.items()}
        env = lambda **kw: dict(schema_version=SCHEMA, snapshot_id=sid, generated_at=iso(now), source_freshness=fresh, **kw)
        docs = {"status.json": env(data=status), "summary.json": env(data=summ), "models.json": env(items=models),
                "candidates.json": env(items=cands), "learning.json": env(data=learning), "incidents.json": env(data=incidents_doc(db, fresh)),
                "performance.json": env(data=perf)}
        details = {f"models/{SAFE.sub('_', m['id'])}.json": env(data=model_detail(db, now, proto, m, cands)) for m in models}
        for name, doc in {**docs, **details}.items():
            _write(out / name, doc)
        manifest = env(data=dict(files=sorted(list(docs) + list(details)), protocol=proto["version"]))
        _write(out / "manifest.json", manifest)  # last: readers treat the manifest as the commit marker
        return f"published {len(docs) + len(details)} files snapshot {sid}"
    except Exception as err:
        return f"export failed, previous snapshot retained: {type(err).__name__}: {err}"
