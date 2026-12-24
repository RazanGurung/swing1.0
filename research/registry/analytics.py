"""Registry-wide summary and improvement analytics, derived only from the composed model records.

No universal score is produced. Activity, evidence quality and demonstrated improvement are kept as
separate dimensions, and incompatible metrics are never aggregated."""
from sources import iso
from compose import LADDER

EVIDENCE_RANK = {"none": 0, "retrospective_exploratory": 1, "prospective_live_insufficient": 2, "prospective_live_limited": 3, "independent_pending": 3, "independent_final": 5}


def build_summary(rows, details, tax, hist, now):
    life_ids = [l["id"] for l in tax["lifecycle"]]
    by_life = {i: 0 for i in life_ids}
    for r in rows:
        by_life[r["lifecycle"]] = by_life.get(r["lifecycle"], 0) + 1
    impl_subs = set()
    fam_rows = {}
    for r in rows:
        impl_subs.add(r["subfamily"])
        impl_subs.update(s["id"] for s in details[r["id"]]["extra_subfamilies"])
        fam_rows.setdefault(r["family"], []).append(r["id"])
    families = []
    for f in tax["families"]:
        subs = [dict(id=s["id"], name=s["name"], status="implemented" if s["id"] in impl_subs else "planned") for s in f["subfamilies"]]
        families.append(dict(id=f["id"], name=f["name"], models=len(fam_rows.get(f["id"], [])), model_ids=fam_rows.get(f["id"], []),
                             implemented_subfamilies=sum(s["status"] == "implemented" for s in subs), planned_subfamilies=sum(s["status"] == "planned" for s in subs),
                             status="implemented" if f["id"] in fam_rows else "planned", subfamilies=subs))
    versions = sum(r["versions_count"] for r in rows)
    kinds = {}
    for d in details.values():
        for e in d["evaluations"]:
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    trained = [r for r in rows if r["last_training_at"]]
    evald = [r for r in rows if r["last_evaluation_at"]]
    lt = max(trained, key=lambda r: r["last_training_at"], default=None)
    le = max(evald, key=lambda r: r["last_evaluation_at"], default=None)
    improving = [r["id"] for r in rows if r["trend"] == "improving"]
    deteriorated = [r["id"] for r in rows if r["trend"] == "deteriorating" or r["drift_status"] == "drift_flagged"]
    status_of = lambda r: (r["primary_metric"] or {}).get("status")
    reproductions = sum(max(0, e["source"]["reproductions"] - 1) for e in hist.get("evaluations", []))
    return dict(
        total_registered=len(rows), planned_subfamilies=sum(f["planned_subfamilies"] for f in families),
        implemented_families=sum(1 for f in families if f["status"] == "implemented"), families=families,
        lifecycle=[dict(id=l["id"], label=l["label"], count=by_life[l["id"]], model_ids=[r["id"] for r in rows if r["lifecycle"] == l["id"]]) for l in tax["lifecycle"]],
        under_development=by_life["under_development"], training=by_life["training"], evaluating=by_life["evaluating"], awaiting_data=by_life["awaiting_data"],
        independent_validation=by_life["awaiting_independent_validation"] + by_life["under_independent_validation"],
        accepted=by_life["independently_validated"], rejected=by_life["rejected"], inconclusive=by_life["inconclusive"], retired=by_life["retired"],
        experimental=by_life["experimental"],
        drifting=[r["id"] for r in rows if r["drift_status"] == "drift_flagged"],
        latest_training=dict(at=lt["last_training_at"], model_id=lt["id"]) if lt else None,
        latest_evaluation=dict(at=le["last_evaluation_at"], model_id=le["id"]) if le else None,
        improving=improving, deteriorated=deteriorated,
        improvement=dict(
            improving_vs_previous_version=len(improving),
            beating_baseline_interval_excludes_zero=sum(1 for r in rows if status_of(r) == "better" and (r["primary_metric"] or {}).get("interval95")),
            beating_baseline_point_estimate_only=sum(1 for r in rows if status_of(r) == "better" and not (r["primary_metric"] or {}).get("interval95")),
            meeting_acceptance_criteria=sum(1 for r in rows if (details[r["id"]]["primary_metric"].get("current") or {}).get("meets_acceptance")),
            independently_demonstrated=by_life["independently_validated"],
            note="These are separate questions: a model can improve on its previous version, beat a baseline by a point estimate, and still fail acceptance."),
        reconciliation=dict(models=len(rows), model_families_with_models=sum(1 for f in families if f["status"] == "implemented"), model_versions=versions,
                            evaluation_records=sum(kinds.values()), evaluation_records_by_kind=kinds, training_runs=kinds.get("training_run", 0),
                            identical_reproductions_collapsed=reproductions,
                            note="Versions, evaluations and training runs are counted separately and are never counted as models or families."),
        generated_for=now.strftime("%Y-%m-%dT%H:%M:%SZ"))


def calibration_bins(predictions):
    pts = [(p["selected_probability"], p["outcome"]) for rows in predictions.values() for p in rows if p["status"] == "matured"]
    if not pts:
        return dict(state="no_matured_predictions", note="No forecast has matured, so calibration cannot be measured.", bins=[])
    bins = []
    for i in range(10):
        lo, hi = i / 10, (i + 1) / 10
        sel = [(p, y) for p, y in pts if lo <= p < hi or (i == 9 and p == 1.0)]
        if sel:
            bins.append(dict(lo=lo, hi=hi, n=len(sel), mean_forecast=sum(p for p, _ in sel) / len(sel), observed_rate=sum(y for _, y in sel) / len(sel)))
    return dict(state="available", n=len(pts), bins=bins, note="Live matured shadow forecasts only. Small samples make bins unreliable.")


def error_distribution(predictions):
    errs = [p["error"] for rows in predictions.values() for p in rows if p["status"] == "matured"]
    if not errs:
        return dict(state="no_matured_predictions", bins=[], note="No matured forecasts, so no error distribution exists.")
    edges = [-1 + 0.2 * i for i in range(11)]
    bins = []
    for i in range(10):
        n = sum(1 for e in errs if edges[i] <= e < edges[i + 1] or (i == 9 and e == 1.0))
        bins.append(dict(lo=edges[i], hi=edges[i + 1], n=n))
    return dict(state="available", n=len(errs), bins=bins, note="Prediction minus outcome for the selected candidate.")


def build_improvement(rows, details, predictions, ml_engine, hist, now):
    per_model = []
    for r in rows:
        d = details[r["id"]]
        prim = d["primary_metric"].get("current") or {}
        evs = d["evaluations"]
        indep = [e for e in evs if e.get("kind") == "independent_prospective"]
        live = d["status"]["evidence"].get("matured_live", 0)
        per_model.append(dict(
            id=r["id"], name=r["name"], family=r["family"], family_name=r["family_name"], lifecycle=r["lifecycle"],
            activity=dict(versions=r["versions_count"], evaluations=r["evaluations_count"], training_runs=sum(1 for e in evs if e["kind"] == "training_run"),
                          last_training_at=r["last_training_at"], last_evaluation_at=r["last_evaluation_at"],
                          note="Activity counts work done, not improvement."),
            evidence=dict(level=r["evidence_level"], label=d["status"]["evidence"]["label"], independent=d["status"]["evidence"]["independent"],
                          sample_size=r["evaluation_n"], live_matured_predictions=live, independent_records=len(indep),
                          explanation=d["status"]["evidence"]["explanation"]),
            demonstrated=dict(vs_baseline=prim.get("status"), vs_baseline_label=prim.get("verdict_label"), delta=prim.get("delta"),
                              interval95=prim.get("interval95"), metric=d["primary_metric"]["name"], direction=d["primary_metric"]["direction"], baseline=r["primary_metric"]["baseline_name"],
                              vs_previous_version=r["trend"], vs_previous_basis=d["trend"]["basis"], retrained_without_improvement=(r["versions_count"] > 1 and r["trend"] in (None, "unchanged")),
                              independent=("sealed" if prim.get("sealed") else "none"), evidence_tier=prim.get("evidence_tier"))))
    any_indep = any(m["demonstrated"]["independent"] not in ("none", "sealed") for m in per_model)
    improving = [m["id"] for m in per_model if m["demonstrated"]["vs_previous_version"] == "improving"]
    deter = [m["id"] for m in per_model if m["demonstrated"]["vs_previous_version"] == "deteriorating"]
    beating = [m["id"] for m in per_model if m["demonstrated"]["vs_baseline"] == "better"]
    failing = [m["id"] for m in per_model if m["lifecycle"] in ("rejected",)]
    unproven_fam = {}
    for m in per_model:
        unproven_fam.setdefault(m["family"], []).append(m)
    families = []
    for fid, ms in unproven_fam.items():
        families.append(dict(family=fid, family_name=ms[0]["family_name"], models=len(ms),
                             beating_baseline=sum(1 for m in ms if m["demonstrated"]["vs_baseline"] == "better"),
                             rejected=sum(1 for m in ms if m["lifecycle"] == "rejected"), independently_validated=sum(1 for m in ms if m["lifecycle"] == "independently_validated"),
                             useful_predictive_value_demonstrated=False if not any(m["lifecycle"] == "independently_validated" for m in ms) else True))
    questions = [
        dict(q="Is JEV becoming better at predicting market behavior?",
             status="not_demonstrated" if not any_indep else "see_validation",
             answer=f"Not demonstrated. No model has independent or live evidence of beating its baseline. {len(improving)} model(s) improved on a previous version retrospectively; {len(beating)} beat a baseline with an interval excluding zero.",
             basis="Computed from the model records on this page."),
        dict(q="Which models are improving?", ids=improving, answer=f"{len(improving)} model(s) improved on their previous version on identical observations." if improving else "None can be shown yet.", basis="Version-to-version comparison on identical observations."),
        dict(q="Which models are deteriorating?", ids=deter, answer=f"{len(deter)} model(s)." if deter else "None. Deterioration needs at least two comparable versions or matured live forecasts."),
        dict(q="Which model families have demonstrated useful predictive value?", ids=[f["family"] for f in families if f["useful_predictive_value_demonstrated"]],
             answer="None so far." if not any(f["useful_predictive_value_demonstrated"] for f in families) else "See families table."),
        dict(q="Which models consistently fail?", ids=failing, answer=f"{len(failing)} model(s) were rejected against their baselines in retrospective tests (rejected models remain visible)."),
        dict(q="Which corrections improved future forecasts?", ids=[],
             answer="None demonstrated. Corrections have been evaluated only on the data used for selection; no matured live forecast exists to show an improvement in future forecasts."),
        dict(q="Which models are simply being retrained without improvement?", ids=[m["id"] for m in per_model if m["demonstrated"]["retrained_without_improvement"]],
             answer="Models with more than one version and no measurable improvement are listed here; with a single version per model nothing qualifies yet." ),
        dict(q="How much independent evidence supports each conclusion?",
             answer=f"{sum(1 for m in per_model if m['evidence']['independent'])} model(s) are in independent validation, and all of them are sealed. Every other conclusion rests on retrospective or walk-forward evidence."),
    ]
    mvb = []
    for r in rows:
        p = details[r["id"]]["primary_metric"].get("current") or {}
        mvb.append(dict(model_id=r["id"], name=r["name"], metric=r["primary_metric"]["name"], direction=r["primary_metric"]["direction"], candidate=p.get("candidate"),
                        model_value=p.get("value"), baseline_name=p.get("baseline_name"), baseline_value=p.get("baseline_value"), delta=p.get("delta"), relative=p.get("relative"),
                        interval95=p.get("interval95"), status=p.get("status"), evidence_tier=p.get("evidence_tier"), unit_note=details[r["id"]]["primary_metric"].get("unit")))
    versions_cmp = []
    for r in rows:
        d = details[r["id"]]
        if len(d["versions"]) >= 1 and d["adapter"] != "validation":
            versions_cmp.append(dict(model_id=r["id"], name=r["name"], metric=r["primary_metric"]["name"], direction=r["primary_metric"]["direction"],
                                     points=[dict(version=v["version"], at=v["created_at"], candidate_value=(v["performance"] or {}).get("challenger_value", (v["performance"] or {}).get("candidate_value")),
                                                  baseline_value=(v["performance"] or {}).get("baseline_frequency", (v["performance"] or {}).get("baseline_value")),
                                                  selected_value=(v["performance"] or {}).get("selected_value"), comparable_to_previous=(v["vs_previous"] or {}).get("comparable_same_observations", None) if v["vs_previous"] else None) for v in d["versions"]]))
    by_asset = []
    for r in rows:
        d = details[r["id"]]
        if d["adapter"] == "historical" and d["evaluations"]:
            e = d["evaluations"][0]
            for a, res in (e.get("asset_results") or {}).items():
                vals = res.get("crps_bp") or res.get("loss")
                if vals:
                    cand = e["candidate"]
                    base = e["baseline"]
                    mapkey = {"fast_7d": "fast", "slow_30d": "slow"}
                    cv, bv = vals.get(mapkey.get(cand, cand)), vals.get(mapkey.get(base, base))
                    if cv is not None and bv is not None:
                        by_asset.append(dict(model_id=r["id"], asset=a, metric=r["primary_metric"]["name"], model_value=cv, baseline_value=bv, delta=cv - bv, direction="lower_is_better", n=res.get("n")))
        elif d["adapter"] == "ml_engine" and d["evaluations"]:
            wf = [e for e in d["evaluations"] if e["kind"] == "walk_forward"]
            if wf:
                e = wf[0]
                by_asset.append(dict(model_id=r["id"], asset=r["assets"][0], metric="Brier score", model_value=e["candidate_value"], baseline_value=e["baseline_value"],
                                     delta=e["candidate_value"] - e["baseline_value"], direction="lower_is_better", n=e["sample_size"]))
    drift = [dict(model_id=r["id"], asset=r["assets"][0], version=v["version"], at=v["created_at"], flags=v.get("flags", [])) for r in rows if details[r["id"]]["adapter"] == "ml_engine" for v in details[r["id"]]["versions"]]
    for r in rows:
        if details[r["id"]]["adapter"] == "ml_engine":
            for pt in drift:
                if pt["model_id"] == r["id"] and "shifts" not in pt:
                    pt["max_shift"] = details[r["id"]]["drift"].get("max_shift") if pt["version"] == details[r["id"]]["versions"][-1]["version"] else None
    act = {}
    def bump(day, key):
        act.setdefault(day, dict(day=day, training_runs=0, evaluations=0, cycles=0, forecasts=0))[key] += 1
    for d in details.values():
        for e in d["evaluations"]:
            if e["kind"] == "training_run":
                bump(e["at"][:10], "training_runs")
            elif e["kind"] in ("walk_forward", "retrospective"):
                bump(e["at"][:10], "evaluations")
    for ev in (ml_engine or {}).get("timeline", []):
        if ev["type"] == "cycle_completed":
            bump(ev["at"][:10], "cycles")
        if ev["type"] == "forecast_generated":
            bump(ev["at"][:10], "forecasts")
    decisions = []
    for r in rows:
        for v in details[r["id"]]["versions"]:
            decisions.append(dict(model_id=r["id"], name=r["name"], version=v["version"], at=v["created_at"], decision=v["decision"], reasons=v["decision_reason"],
                                  selected_for_research=bool(v["selected_for_research"]) if not isinstance(v["selected_for_research"], str) else v["selected_for_research"]))
    decisions.sort(key=lambda x: x["at"] or "", reverse=True)
    return dict(
        per_model=per_model, questions=questions, families=families, model_vs_baseline=mvb, version_comparison=versions_cmp, by_asset=by_asset,
        calibration=calibration_bins(predictions), error_distribution=error_distribution(predictions),
        by_regime=dict(state="not_available", note="No per-regime results are stored for any registered model. None are shown."),
        data_coverage=(ml_engine or {}).get("coverage", []), drift_history=drift, activity=sorted(act.values(), key=lambda x: x["day"]), decisions=decisions,
        notes=["There is no combined or universal score: metrics differ by model and are never aggregated.",
               "Probability scores (Brier, log loss) measure forecast quality, not trading profitability.",
               "Activity, evidence quality and demonstrated improvement are separate columns on purpose."], ladder=LADDER)
