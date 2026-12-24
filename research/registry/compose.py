"""Compose registry documents from curated definitions + historical evidence + live source adapters.

Every count and status is derived from records. Planned capabilities appear only in the taxonomy.
Nothing here performs model computation: it reshapes stored values (and, where marked `derived`, recomputes
simple comparisons from stored numbers using the engine's own published rules)."""
import json
from pathlib import Path

from sources import BAR, age_seconds, iso, parse_iso

HERE = Path(__file__).resolve().parent
SCHEMA = 1
FLAG_TEXT = {
    "weak_vs_frequency": "The challenger did not beat the training-frequency baseline by at least 0.001 Brier on both the validation ranking and the untouched test fold.",
    "weak_vs_coin": "The challenger did not beat the 50% baseline by at least 0.001 Brier on both the validation ranking and the untouched test fold.",
    "offset_instability": "The challenger did not improve on the baseline for both alternating target offsets on the final fold.",
    "bias": "Absolute mean probability bias on the final fold exceeded 0.05.",
    "overfit_warning": "Test-fold Brier exceeded training Brier by more than 0.02.",
    "drift": "A feature's standardized mean shift exceeded 1, or live Brier was degraded by more than 0.02 versus frequency.",
}
LADDER = [
    {"stage": 1, "label": "Mistake observed"},
    {"stage": 2, "label": "Possible explanation identified"},
    {"stage": 3, "label": "Correction proposed"},
    {"stage": 4, "label": "Correction implemented"},
    {"stage": 5, "label": "Correction evaluated"},
    {"stage": 6, "label": "Improvement independently demonstrated"},
]
NOT_RECORDED = "Explanation not recorded"
PRIMARY_CONTRAST = {"stat-response": "vs_direction", "stat-volatility-horizon": "vs_30day", "regime-large-move-state": "vs_seven_day",
                    "regime-market-v1": "vs_30day", "tech-direction-features": "vs_direction"}


def load_definitions(base=None):
    """Definitions live in plain JSON so a new model family is a data change, not a code change."""
    base = Path(base) if base else HERE
    models = json.loads((base / "definitions" / "models.json").read_text())["models"]
    tax = json.loads((base / "definitions" / "taxonomy.json").read_text())
    hist_path = base / "historical" / "historical_evidence.json"
    hist = json.loads(hist_path.read_text()) if hist_path.exists() else {"evaluations": [], "dataset": None}
    return models, tax, hist


def rel(delta, base):
    return None if base in (None, 0) or delta is None else delta / abs(base)


def verdict_label(v):
    return {"better": "Better than baseline (interval excludes zero)", "worse": "Worse than baseline (interval excludes zero)",
            "no_clear_difference": "No clear difference (interval includes zero)",
            "worse_point_estimate": "Worse than baseline (point estimate, no interval)",
            "better_point_estimate": "Better than baseline (point estimate, no interval)",
            "sealed": "Sealed until the final evaluation"}.get(v, "Unknown")


def verdict_status(v):
    if v in ("better", "better_point_estimate"):
        return "better"
    if v in ("worse", "worse_point_estimate"):
        return "worse"
    if v == "sealed":
        return "sealed"
    return "no_clear_difference" if v else None


# ------------------------------------------------------------------ ML engine

def ml_per_asset(ml, asset):
    st = (ml.get("status") or {}).get(asset) if ml else None
    db = ml.get("db") if ml else None
    versions = [v for v in (db or {}).get("versions", []) if v["a"] == asset]
    forecasts = [f for f in (db or {}).get("forecasts", []) if f["a"] == asset]
    outcomes = {o["i"]: o for o in (db or {}).get("outcomes", []) if o["a"] == asset}
    return st, versions, forecasts, outcomes


def candidate_table(body):
    """Per-candidate comparison for one stored version body (values stored; criteria checks derived)."""
    folds, rank = body["folds"], body["ranking"]
    test, train_last = folds[-1]["test"], folds[-1]["train"]
    base, coin = "frequency", "coin"
    rows = []
    for k in sorted(test, key=lambda x: rank[x]):
        t = test[k]
        is_c = k == body["challenger"]
        row = dict(candidate=k, role="baseline" if k in (base, coin) else "candidate", feature_set=k.replace("_adjusted", ""),
                   adjusted=k.endswith("_adjusted"), training_brier=train_last[k]["brier"], validation_brier=rank[k],
                   validation_folds=[folds[0]["test"][k]["brier"], folds[1]["test"][k]["brier"]],
                   test_brier=t["brier"], test_logloss=t["logloss"], test_bias=t["bias"], test_offsets=t["offsets"],
                   false_up=t["false_up"], false_down=t["false_down"],
                   vs_frequency=t["brier"] - test[base]["brier"], vs_coin=t["brier"] - test[coin]["brier"],
                   is_challenger=is_c, is_selected=k == body["selected"], tested_as_winner=is_c)
        if k not in (base, coin):
            row["criteria"] = dict(
                validation_vs_frequency=rank[k] <= rank[base] - .001, validation_vs_coin=rank[k] <= rank[coin] - .001,
                test_vs_frequency=t["brier"] <= test[base]["brier"] - .001, test_vs_coin=t["brier"] <= test[coin]["brier"] - .001,
                offsets_vs_frequency=not any(x is None or y is None or x >= y for x, y in zip(t["offsets"], test[base]["offsets"])),
                bias_ok=abs(t["bias"]) <= .05, overfit_ok=t["brier"] - train_last[k]["brier"] <= .02)
            row["derived_note"] = "Criteria recomputed from stored scores using the engine's published selection rule."
            row["rejection_reasons"] = [FLAG_TEXT[f] for f in body["flags"]] if is_c else None
        rows.append(row)
    return rows


def ml_versions(vers):
    out, prev = [], None
    for v in vers:
        b = v["body"]
        test = b["folds"][-1]["test"]
        ch = b["challenger"]
        reason = {"initial": "Initial fit", "scheduled": "Scheduled retraining (enough newly matured rows)",
                  "deterioration": "Retraining after degraded live Brier"}.get(b.get("reason"), b.get("reason") or NOT_RECORDED)
        perf = dict(metric="brier", baseline_frequency=test["frequency"]["brier"], baseline_coin=test["coin"]["brier"], challenger=ch,
                    challenger_value=test[ch]["brier"], selected=b["selected"], selected_value=test[b["selected"]]["brier"],
                    challenger_vs_frequency=test[ch]["brier"] - test["frequency"]["brier"])
        vs_prev = None
        if prev:
            same = b["folds"][-1]["first_issue"] == prev["folds"][-1]["first_issue"]
            vs_prev = dict(comparable_same_observations=same,
                           note=("Evaluated on identical final-fold observations." if same else
                                 "Final test folds cover different observations; Brier values are not directly comparable."),
                           selected_value_before=prev["folds"][-1]["test"][prev["selected"]]["brier"], selected_value_after=perf["selected_value"])
        out.append(dict(
            version=v["v"], parent_version=v["v"] - 1 if v["v"] > 1 else None, created_at=iso(v["created"]),
            change_summary=f"{reason}; {b['n']} eligible rows through slot {iso(b['last'] * BAR)}.", reason=reason,
            features_added=[], features_removed=[], feature_change_note="No feature changes are recorded: the feature families are fixed in design.json.",
            config_changes=[], config_change_note="No configuration changes are recorded between versions.",
            performance=perf, vs_previous=vs_prev,
            decision="baseline_retained" if b["selected"] == "frequency" else "candidate_selected_for_research",
            decision_reason=[FLAG_TEXT[f] for f in b["flags"]] or ["All acceptance criteria were met."],
            selected_for_research=b["selected"], challenger=ch, flags=b["flags"], training_digest=b.get("training_digest"),
            eligible_rows=b["n"], last_matured_slot=iso(b["last"] * BAR), current=False, derived=False,
            source="trackb-ml/state/research.sqlite:versions"))
        prev = b
    if out:
        out[-1]["current"] = True
    return out


def ml_mistakes(vers, forecasts, outcomes):
    matured = [f for f in forecasts if f["i"] in outcomes]
    m = dict(ladder=LADDER, matured=len(matured), pending=len(forecasts) - len(matured), patterns=[], corrections=[])
    if matured:
        fu = fd = 0
        errs, sel, base = [], [], []
        for f in matured:
            o = outcomes[f["i"]]
            p = f["p"][f["choice"]]
            fu += p > .5 and not o["y"]
            fd += p <= .5 and bool(o["y"])
            errs.append(p - o["y"])
            sel.append(o["loss"][f["choice"]])
            base.append(o["loss"]["frequency"])
        m.update(state="available", observed=dict(
            n=len(matured), false_up=int(fu), false_down=int(fd), mean_error=sum(errs) / len(errs), brier_selected=sum(sel) / len(sel),
            brier_baseline=sum(base) / len(base), scope="Live matured shadow forecasts (genuine out-of-sample)"))
    else:
        m.update(state="no_matured_predictions", observed=None, note="No forecast has matured yet, so no live prediction error exists. Nothing is estimated.")
    if vers:
        test = vers[-1]["body"]["folds"][-1]["test"]
        m["walk_forward_observed"] = dict(
            scope="Untouched final walk-forward fold of the latest version (historical, not live)", version=vers[-1]["v"],
            candidates={k: dict(false_up=t["false_up"], false_down=t["false_down"], bias=t["bias"]) for k, t in test.items()})
        seen = {}
        for v in vers:
            for flag in v["body"]["flags"]:
                seen.setdefault(flag, []).append(v["v"])
        for flag, vs in seen.items():
            m["patterns"].append(dict(id=f"flag:{flag}", kind="candidate_failure_flag", description=FLAG_TEXT[flag], first_seen_version=vs[0],
                                      versions=vs, stage=1, stage_label=LADDER[0]["label"], explanation=NOT_RECORDED, source="versions.body.flags"))
        for fam in ("price", "activity", "combined"):
            raw, adj = test[fam], test[fam + "_adjusted"]
            m["corrections"].append(dict(
                id=f"bias_adjust:{fam}:v{vers[-1]['v']}", family=fam, version=vers[-1]["v"],
                description="Half the mean signed probability residual of the last 168 matured rows, capped at +/-0.05.",
                before=dict(brier=raw["brier"], bias=raw["bias"]), after=dict(brier=adj["brier"], bias=adj["bias"]),
                brier_change=adj["brier"] - raw["brier"], bias_change=abs(adj["bias"]) - abs(raw["bias"]), same_observations=True,
                stage=5, stage_label=LADDER[4]["label"], independent_improvement=False,
                independent_note="Evaluated on the same walk-forward fold the engine uses for selection; no independent or live demonstration yet.",
                derived=True, source="versions.body.folds[-1].test (raw vs adjusted candidate)"))
    return m


def ml_predictions(asset, forecasts, outcomes):
    rows = []
    for f in forecasts:
        o = outcomes.get(f["i"])
        p = f["p"][f["choice"]]
        r = dict(id=f"{asset}:{f['i']}", asset=asset, slot_open=iso(f["i"] * BAR), issued_at=iso(f["issued"]), version=f["v"],
                 choice=f["choice"], probabilities=f["p"], selected_probability=p, call="up" if p > .5 else "down", confidence=max(p, 1 - p),
                 target_window_start=iso((f["i"] + 2) * BAR), target_window_end=iso((f["i"] + 4) * BAR), matures_at=iso((f["i"] + 4) * BAR),
                 status="matured" if o else "pending", outcome=None, losses=None, error=None, correct=None, error_type=None)
        if o:
            r.update(outcome=o["y"], losses=o["loss"], error=p - o["y"], correct=(p > .5) == bool(o["y"]),
                     error_type=("false_up" if p > .5 and not o["y"] else "false_down" if p <= .5 and o["y"] else None))
        rows.append(r)
    rows.sort(key=lambda r: r["slot_open"], reverse=True)
    return rows


def ml_evaluations(mid, vers, forecasts, outcomes):
    out = []
    for v in vers:
        b = v["body"]
        test = b["folds"][-1]["test"]
        ch = b["challenger"]
        out.append(dict(id=f"{mid}:v{v['v']}:training", kind="training_run", label="Training run", version=v["v"], at=iso(v["created"]),
                        is_future_performance=False, evidence_tier="training",
                        summary=dict(eligible_rows=b["n"], training_rows=1680, reason=b.get("reason"), training_digest=b.get("training_digest")), source="versions"))
        out.append(dict(
            id=f"{mid}:v{v['v']}:walk_forward", kind="walk_forward", label="Walk-forward evaluation (3 folds)", version=v["v"], at=iso(v["created"]),
            is_future_performance=False, evidence_tier="walk_forward", metric_id="brier", candidate=ch, baseline="frequency",
            candidate_value=test[ch]["brier"], baseline_value=test["frequency"]["brier"], sample_size=168,
            contrasts={"vs_frequency": dict(delta=test[ch]["brier"] - test["frequency"]["brier"], interval95=None,
                                            verdict="better_point_estimate" if test[ch]["brier"] < test["frequency"]["brier"] else "worse_point_estimate"),
                       "vs_coin": dict(delta=test[ch]["brier"] - test["coin"]["brier"], interval95=None,
                                       verdict="better_point_estimate" if test[ch]["brier"] < test["coin"]["brier"] else "worse_point_estimate")},
            reference_scores={k: t["brier"] for k, t in test.items()},
            decision=dict(outcome="baseline_retained" if b["selected"] == "frequency" else "candidate_selected",
                          text="; ".join(FLAG_TEXT[f] for f in b["flags"]) or "All criteria met."), flags=b["flags"], promotion=False, source="versions"))
    matured = [f for f in forecasts if f["i"] in outcomes]
    out.append(dict(id=f"{mid}:prospective", kind="prospective", label="Live shadow forecasts", version=vers[-1]["v"],
                    at=iso(max([f["issued"] for f in forecasts], default=vers[-1]["created"])), is_future_performance=True,
                    evidence_tier="prospective_shadow", summary=dict(issued=len(forecasts), matured=len(matured), pending=len(forecasts) - len(matured)),
                    note="No forecast has matured yet; no live performance exists." if not matured else "Live matured shadow forecasts.", source="forecasts, outcomes"))
    out.sort(key=lambda e: e["at"], reverse=True)
    return out


def engine_health(ml, now):
    stt = ml.get("status") if ml else None
    if not stt:
        return dict(state="unknown", explanation="status.json could not be read.", as_of=None, age_seconds=None)
    age = age_seconds(stt.get("asof"), now)
    # The launcher runs hourly (:23) and at each 4h slot (:34); a fresh status is under ~75 minutes old.
    if age is None:
        state, why = "unknown", "status.json has no readable asof time."
    elif age <= 75 * 60:
        state, why = "healthy", f"Last successful cycle {int(age // 60)} min ago (hourly cadence)."
    elif age <= 3 * 3600:
        state, why = "delayed", f"Last successful cycle {int(age // 60)} min ago; at least one hourly cycle is missing."
    else:
        state, why = "stale", f"Last successful cycle {int(age // 3600)} h ago. An old status file is not evidence of health."
    j = (ml or {}).get("journal") or {}
    if j.get("state") in ("ok", "empty") and j.get("failure_count"):
        why += f" The service journal records {j['failure_count']} failed attempt(s) in its retained window."
    return dict(state=state, explanation=why, as_of=stt.get("asof"), age_seconds=age)


def build_ml_engine(ml, now):
    if not ml or not ml.get("status"):
        return dict(state="unavailable", message="Engine status is not readable from this host.")
    stt, design, db = ml["status"], ml["design"] or {}, ml.get("db")
    health = engine_health(ml, now)
    assets, candidates, champions, timeline, coverage = {}, {}, {}, [], []
    for a in design.get("assets", ["BTC", "ETH"]):
        s, versions, forecasts, outcomes = ml_per_asset(ml, a)
        if not s:
            continue
        thr = 12 if s["live"].get("degraded") else 42
        latest = versions[-1] if versions else None
        assets[a] = dict(
            current_version=s["version"], eligible_observations=s["eligible"], newly_matured=s["new_rows"], retrain_threshold=thr,
            retrain_progress=min(1.0, s["new_rows"] / thr), threshold_note="42 newly matured rows; 12 when live Brier is degraded.",
            latest_close=s["latest_close"], late_candles=s["late"], gap_candles=s["gaps"], forecast_status=s["forecast"],
            forecasts_pending=s["pending"], matured_predictions=sum(1 for f in forecasts if f["i"] in outcomes),
            total_forecasts=(db or {}).get("totals", {}).get("forecasts"), live=s["live"], choice=s["choice"], challenger=s["challenger"],
            flags=s["flags"], last_training_at=iso(latest["created"]) if latest else None)
        if latest:
            body = latest["body"]
            test = body["folds"][-1]["test"]
            ch = body["challenger"]
            candidates[a] = dict(version=latest["v"], rows=candidate_table(body), drift_shifts=body["shifts"], drift_max=max(body["shifts"]),
                                 acceptance_text=design.get("selection"), correction_text=design.get("correction"))
            champions[a] = dict(
                selected=body["selected"], baseline="frequency", coin_baseline="coin", challenger=ch,
                other_challengers=[k for k in test if k not in ("frequency", "coin", ch)],
                comparison=dict(metric="brier", challenger_value=test[ch]["brier"], frequency_value=test["frequency"]["brier"], coin_value=test["coin"]["brier"], required_improvement=0.001),
                retained_because=[FLAG_TEXT[f] for f in body["flags"]], performance_improved=test[ch]["brier"] < test["frequency"]["brier"] - .001,
                sufficient_evidence=False,
                evidence_note=f"{assets[a]['matured_predictions']} live forecast(s) have matured; no live evidence can support a selection yet.",
                research_only_note="Selection for research is not authorization for live trading (production=false).")
        for v in versions:
            b = v["body"]
            at = iso(v["created"])
            timeline += [
                dict(at=at, asset=a, type="retraining_triggered", derived=False, text=f"Version {v['v']} fitted ({b.get('reason')}).", source="versions"),
                dict(at=at, asset=a, type="candidates_evaluated", derived=True, text=f"Version {v['v']}: 8 candidates scored on three walk-forward folds.", source="versions.body"),
                dict(at=at, asset=a, type="candidate_rejected" if b["flags"] else "research_model_selected", derived=True,
                     text=(f"Challenger {b['challenger']} rejected ({', '.join(b['flags'])})." if b["flags"] else f"{b['challenger']} selected."), source="versions.body.flags"),
                dict(at=at, asset=a, type="baseline_retained" if b["selected"] == "frequency" else "research_model_selected", derived=True, text=f"Selected: {b['selected']}.", source="versions.body.selected")]
            if "drift" in b["flags"]:
                timeline.append(dict(at=at, asset=a, type="drift_detected", derived=True, text=f"Drift flag on version {v['v']}.", source="versions.body.flags"))
        for f in forecasts:
            timeline.append(dict(at=iso(f["issued"]), asset=a, type="forecast_generated", derived=False, text=f"Forecast for slot {iso(f['i'] * BAR)} issued (choice {f['choice']}).", source="forecasts"))
            if f["i"] in outcomes:
                timeline.append(dict(at=iso((f["i"] + 4) * BAR), asset=a, type="outcome_matured", derived=True, text=f"Outcome matured for slot {iso(f['i'] * BAR)} (scheduled maturity time).", source="outcomes"))
    for r in (db or {}).get("runs", []):
        for a, rep in r["report"].items():
            if isinstance(rep, dict) and "eligible" in rep:
                coverage.append(dict(at=iso(r["at"]), asset=a, eligible=rep["eligible"], new_rows=rep["new_rows"], late=rep["late"], gaps=rep["gaps"], pending=rep["pending"], forecast=rep["forecast"]))
        timeline.append(dict(at=iso(r["at"]), asset="*", type="cycle_completed", derived=False, text="Engine cycle completed and committed.", source="runs"))
    timeline.sort(key=lambda e: e["at"], reverse=True)
    j = ml.get("journal") or {}
    runs = (db or {}).get("runs", [])
    nf = ml.get("next_fire")
    return dict(
        state="ok",
        design=dict(version=design.get("version"), target=design.get("target"), assets=design.get("assets"), features=design.get("features"), families=design.get("families"),
                    selection=design.get("selection"), drift=design.get("drift"), retrain=design.get("retrain"), correction=design.get("correction"), production=design.get("production", False)),
        health=dict(health, production=stt.get("production", False), manifest_sha256=stt.get("manifest_sha256"), last_successful_execution=stt.get("asof"),
                    last_successful_slot=stt.get("slot"), last_attempted_execution=j.get("last_attempt_at"),
                    attempt_source="systemd user journal (retention-limited)" if j.get("state") in ("ok", "empty") else "unavailable",
                    attempts_in_journal=j.get("attempts_in_window"), journal_failures=j.get("failures", []), journal_failure_count=j.get("failure_count"),
                    next_scheduled_execution=nf.strftime("%Y-%m-%dT%H:%M:%SZ") if nf else None, schedule=ml.get("schedule"), schedule_source=ml.get("cron_source"),
                    schedule_note="Next execution is derived from the installed cron schedule; it is not a promise that the run will succeed.",
                    last_training_at=max((x["last_training_at"] for x in assets.values() if x["last_training_at"]), default=None),
                    last_evaluation_at=iso(runs[-1]["at"]) if runs else None),
        assets=assets, candidates=candidates, champions=champions, coverage=coverage[-400:], timeline=timeline[:300],
        error_history=dict(source="systemd user journal", state=j.get("state", "unavailable"), failures=j.get("failures", []),
                           note="The engine persists only successful cycles; failed cycles are visible only in the journal, within its retention."),
        totals=(db or {}).get("totals"))


# ------------------------------------------------------------------ independent validation

def build_validation(val, now):
    if not val or not val.get("status"):
        return dict(state="unavailable", message="Validation status is not readable from this host.", sealed=True)
    st, proto, locked = val["status"], val.get("protocol") or {}, val.get("locked") or {}
    t0 = parse_iso(st["first_issue"]) if st.get("first_issue") else None
    t1 = parse_iso(st["last_deadline"]) if st.get("last_deadline") else None
    slots = proto.get("slots")
    phase = "unknown"
    if t0 and t1:
        phase = "before_start" if now < t0 else "in_progress" if now < t1 else "ended"
    total = slots or 0
    pairs = st.get("pairs", 0)
    asof_age = age_seconds(st.get("asof"), now)
    health = st.get("health") or {}
    stale = any(h.get("stale") for h in health.values()) or (asof_age is not None and asof_age > 2 * 3600)
    final = val.get("final")
    stage = {"before_start": "Awaiting the first holdout issue (coverage diagnostics only)", "in_progress": "Collecting paired forecasts",
             "ended": "Awaiting or reporting the final evaluation"}.get(phase, "Unknown")
    if final:
        stage = "Final evaluation published"
    sealed_msg = ("Predictive performance is sealed. This protocol intentionally withholds interim accuracy, errors, calibration and Brier scores "
                  "until the authorized final evaluation. This dashboard does not compute or display them.")
    return dict(
        state="ok", sealed=final is None, sealed_message=sealed_msg if final is None else "The authorized final evaluation has been published.",
        model=dict(name="Seven-day volatility logistic regression (frozen)", version="frozen-2026-12-24", model_sha256=st.get("model_sha256"),
                   snapshot_sha256=locked.get("snapshot"), assets=locked.get("assets"), comparator="Frozen training event frequency per asset",
                   target="Absolute eight-hour return strictly above the frozen asset threshold"),
        protocol=dict(design=proto.get("design"), target=proto.get("target"), primary=proto.get("primary"), pass_criteria=proto.get("pass"), interim=proto.get("interim"),
                      promotion=proto.get("promotion"), slots=slots, step_hours=proto.get("step_hours"), locked_sha256=proto.get("locked_sha256"),
                      first_close_utc=proto.get("first_close_utc"), authoritative_source="track-b-validation/holdout_protocol.json"),
        timing=dict(phase=phase, start=st.get("first_issue"), end=st.get("last_deadline"), now=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    seconds_until_start=max(0, int((t0 - now).total_seconds())) if t0 else None,
                    seconds_remaining=max(0, int((t1 - now).total_seconds())) if t1 else None,
                    elapsed_fraction=None if not (t0 and t1) or now < t0 else min(1.0, (now - t0).total_seconds() / (t1 - t0).total_seconds())),
        stage=stage,
        coverage=dict(expected_pairs=total, due_pairs=st.get("due"), matched_pairs=pairs,
                      matched_fraction_of_due=(pairs / st["due"]) if st.get("due") else None, matched_fraction_of_total=(pairs / total) if total else None,
                      block_counts=st.get("block_counts") or [], block_size=84, missing=st.get("missing"),
                      min_required_overall=int(-(-0.9 * total // 1)) if total else None, min_required_per_block=int(-(-0.8 * 84 // 1)),
                      revisions_ignored=st.get("revisions_ignored")),
        data_health=health,
        data_health_note="Late means first observed more than 30 minutes after a bar's close. Counts before the first issue are diagnostics only and lie outside the holdout window.",
        pipeline=dict(status=st.get("status"), last_run=st.get("asof"), age_seconds=asof_age, stale=stale, message=st.get("message"), promotion=st.get("promotion", False),
                      input_sha256=st.get("input_sha256"), code=st.get("code")),
        final=final)


# ------------------------------------------------------------------ models

def hist_model(defn, evs):
    evs = sorted(evs, key=lambda e: (e["source"]["evaluated_at"], e["version"]))
    latest = evs[-1]
    pkey = PRIMARY_CONTRAST.get(defn["id"])
    prim = latest["contrasts"].get(pkey) or (next(iter(latest["contrasts"].values())) if latest["contrasts"] else {})
    pv = prim.get("verdict")
    primary = dict(value=latest.get("candidate_value"), baseline_name=defn["baseline_name"], baseline_value=latest.get("baseline_value"), delta=prim.get("delta"),
                   relative=rel(prim.get("delta"), latest.get("baseline_value")), interval95=prim.get("interval95"), verdict=pv, verdict_label=verdict_label(pv),
                   status=verdict_status(pv), comparator=pkey, candidate=latest.get("candidate"), scope=latest.get("aggregation"),
                   as_of=latest["source"]["evaluated_at"], evidence_tier=latest["evidence_tier"], interval_method=latest.get("interval_method"))
    versions, evaluations = [], []
    for idx, e in enumerate(evs):
        s = e["source"]
        pk = e["contrasts"].get(pkey) or next(iter(e["contrasts"].values()), {})
        blended = e["model_id"] == "stat-response" and e["version"] == "v1.1"
        versions.append(dict(
            version=e["version"], parent_version=evs[idx - 1]["version"] if idx else None, created_at=s["evaluated_at"],
            change_summary="Blended partial-pooling mixture of the volume split and its direction parent (weight n/(n+200))." if blended else "First evaluated version.",
            reason="Challenger designed after v1 failed to beat the direction benchmark (Challenger-report.md)." if blended else NOT_RECORDED,
            features_added=[], features_removed=[], feature_change_note="Not recorded in the imported artifacts.", config_changes=[],
            performance=dict(metric=e["metric_id"], candidate=e.get("candidate"), candidate_value=e.get("candidate_value"), baseline_value=e.get("baseline_value"),
                             delta=pk.get("delta"), verdict=pk.get("verdict")),
            vs_previous=e.get("vs_previous_version"), decision="rejected_candidate", decision_reason=[e["decision"]["text"]],
            selected_for_research=False, current=e is latest, derived=False, source=f"historical:{s['reports'][0]['file']}"))
        evaluations.append(dict(
            id=f"{defn['id']}:{e['version']}:{s['scores_sha256'][:10]}", kind=e["kind"], label="Walk-forward retrospective evaluation", version=e["version"], at=s["evaluated_at"],
            is_future_performance=False, evidence_tier=e["evidence_tier"], metric_id=e["metric_id"], candidate=e.get("candidate"), baseline=e.get("baseline"),
            candidate_value=e.get("candidate_value"), baseline_value=e.get("baseline_value"), aggregation=e.get("aggregation"), sample_size=e.get("sample_size"),
            contrasts=e["contrasts"], asset_results=e.get("asset_results"), reference_scores=e.get("reference_scores"), comparisons=e.get("comparisons"), checks=e.get("checks"),
            interval_method=e.get("interval_method"), decision=e["decision"], reproductions=s["reproductions"], reproductions_identical=s["reproductions_identical"],
            run_ids=s["run_ids"], scores_sha256=s["scores_sha256"], reports=s["reports"], promotion=e.get("promotion", False)))
    evaluations.sort(key=lambda e: e["at"], reverse=True)
    return primary, versions, evaluations, latest, evs


HIST_NARRATIVE = {
    "stat-response": [("Direction plus volume performed worse in seven of eight asset-quarter comparisons.", "README.md"),
                      ("High-volume down candles showed the largest error increases in an exploratory subgroup breakdown made after scoring; it cannot validate a new model on the same data.", "README.md")],
}


def hist_mistakes(defn, evs):
    m = dict(state="not_imported", ladder=LADDER, patterns=[], corrections=[], matured=0, pending=0,
             note="Per-origin forecast ledgers exist in the source artifacts but are not imported, so individual predicted-vs-actual errors are not shown.")
    for i, (txt, src) in enumerate(HIST_NARRATIVE.get(defn["id"], [])):
        m["patterns"].append(dict(id=f"report:{i}", kind="report_observation", description=txt, stage=1, stage_label=LADDER[0]["label"],
                                  explanation=NOT_RECORDED, source=src, narrative=True))
    if defn["id"] == "stat-response" and len(evs) >= 2 and evs[-1].get("vs_previous_version"):
        vp = evs[-1]["vs_previous_version"]
        m["patterns"].append(dict(id="report:blend-quarters", kind="report_observation",
                                  description="The blended model beat direction-only only in 2026 Q1 (-0.136 bp) and was worse in Q2-Q4.", stage=1,
                                  stage_label=LADDER[0]["label"], explanation=NOT_RECORDED, source="Challenger-report.md", narrative=True))
        m["corrections"].append(dict(
            id="blend:v1->v1.1", description="Partial pooling toward the direction parent (weight n/(n+200)) to reduce error from sparse volume groups.", version="v1.1",
            before=dict(crps_bp=evs[0]["candidate_value"]), after=dict(crps_bp=evs[0]["candidate_value"] + vp["delta"]), crps_change=vp["delta"],
            same_observations=True, stage=5, stage_label=LADDER[4]["label"], independent_improvement=False,
            independent_note="The blend reduced the original model's error but still scored worse than the direction-only benchmark, on the same reused historical data.",
            derived=False, source="Challenger-report.md; scores.json"))
    return m


def build_models(models, tax, hist, ml, validation_raw, now, struct=None):
    fam_name = {f["id"]: f["name"] for f in tax["families"]}
    sub_name = {s["id"]: s["name"] for f in tax["families"] for s in f["subfamilies"]}
    hist_map = {}
    for e in hist.get("evaluations", []):
        hist_map.setdefault(e["model_id"], []).append(e)
    rows, details, predictions = [], {}, {}
    stt_age = age_seconds(((ml or {}).get("status") or {}).get("asof"), now)
    for d in models:
        mid = d["id"]
        detail = dict(id=mid, name=d["name"], family=d["family"], family_name=fam_name[d["family"]], subfamily=d["subfamily"], subfamily_name=sub_name[d["subfamily"]],
                      extra_subfamilies=[dict(id=s, name=sub_name[s]) for s in d.get("extra_subfamilies", [])], implemented=True, adapter=d["adapter"])
        profile = {k: d.get(k) for k in ("description", "predicts", "purpose", "assumptions", "assets", "timeframe", "horizon", "target", "inputs", "outputs", "limitations")}
        method = {k: d.get(k) for k in ("algorithm", "features", "feature_definitions", "training_config", "label_definition", "training_window", "testing_window", "data_sources",
                                        "minimum_samples", "calibration", "baselines", "acceptance_criteria", "rejection_criteria", "leakage_prevention")}
        pm = dict(d["primary_metric"])
        lifecycle_id, lifecycle_why = d["lifecycle"], d["lifecycle_explanation"]
        versions, evaluations, mistakes, last_train, last_eval, primary = [], [], None, None, None, None
        operational = dict(state="not_applicable", explanation="Offline retrospective analysis; no running service.", as_of=None)
        evidence = dict(level="retrospective_exploratory", label="Retrospective, exploratory", independent=False,
                        explanation="Scored on a previously inspected historical snapshot. This is not future predictive performance.")
        drift = dict(status="not_assessed", explanation="No drift monitor exists for this offline analysis.")
        trend = dict(status=None, basis="Insufficient history: fewer than two comparable versions.")
        freshness = dict(state="static_historical", as_of=None, age_seconds=None)
        validation_stage, sources, data_available, training_n, eval_n = "none", [], True, None, None
        relations = dict(hypotheses=[], experiments=[], findings=[], research_decisions=[], related_models=[], previous_versions=[], subsequent_versions=[],
                         note="No explicit hypothesis, experiment or finding identifiers are recorded against this model. Relationships are never inferred from similar names.")
        if d["adapter"] == "historical":
            evs = hist_map.get(mid, [])
            if not evs:
                data_available = False
                lifecycle_id, lifecycle_why = "awaiting_data", "Historical evidence for this model was not found in the imported artifacts."
            else:
                primary, versions, evaluations, latest, evs = hist_model(d, evs)
                last_eval = latest["source"]["evaluated_at"]
                eval_n = latest.get("sample_size")
                freshness = dict(state="static_historical", as_of=last_eval, age_seconds=age_seconds(last_eval, now))
                vp = latest.get("vs_previous_version")
                if len(evs) >= 2 and vp:
                    trend = dict(status="improving" if vp["delta"] < 0 else "deteriorating",
                                 basis=f"{latest['version']} vs {vp['version']} on identical observations: {vp['metric_id']} {vp['delta']:+.3f} (lower is better). {vp['note']}",
                                 still_worse_than_baseline=bool((primary["delta"] or 0) > 0))
                mistakes = hist_mistakes(d, evs)
                sources = [dict(kind="report", ref=r["file"], sha256=r["sha256"]) for r in latest["source"]["reports"]] + [dict(kind="scores", ref=r) for r in latest["source"]["run_ids"][:1]]
        elif d["adapter"] == "ml_engine":
            asset = d["engine_asset"]
            st, vers, forecasts, outcomes = ml_per_asset(ml, asset)
            health = engine_health(ml, now) if ml else dict(state="unknown", explanation="Engine status unavailable.", as_of=None)
            operational = dict(state=health["state"], explanation=health["explanation"], as_of=health.get("as_of"))
            if not st or not vers:
                data_available = False
                lifecycle_id, lifecycle_why = "awaiting_data", "The engine has not produced a fitted version for this asset."
            else:
                versions = ml_versions(vers)
                latest = vers[-1]["body"]
                test = latest["folds"][-1]["test"]
                ch = latest["challenger"]
                delta = test[ch]["brier"] - test["frequency"]["brier"]
                better = delta < 0
                primary = dict(value=test[ch]["brier"], baseline_name="Training frequency", baseline_value=test["frequency"]["brier"], delta=delta,
                               relative=rel(delta, test["frequency"]["brier"]), interval95=None, verdict="better_point_estimate" if better else "worse_point_estimate",
                               verdict_label=("Better" if better else "Worse") + " than baseline on the final walk-forward fold (point estimate, no interval)",
                               status="better" if better else "worse", comparator="frequency", candidate=ch,
                               scope=f"Best-ranked challenger on the untouched final fold (n=168), version {vers[-1]['v']}", as_of=iso(vers[-1]["created"]),
                               evidence_tier="walk_forward", required_improvement=0.001, meets_acceptance=not latest["flags"])
                last_train = iso(vers[-1]["created"])
                runs = (ml.get("db") or {}).get("runs", [])
                last_eval = iso(runs[-1]["at"]) if runs else last_train
                training_n, eval_n = 1680, 168
                matured = sum(1 for f in forecasts if f["i"] in outcomes)
                evidence = dict(level="prospective_live_insufficient" if matured < 84 else "prospective_live_limited", label="Walk-forward plus live shadow forecasts", independent=False,
                                explanation=f"Walk-forward results exist. {matured} live forecast(s) have matured (the engine needs 84 to assess live degradation); none is independent validation.",
                                matured_live=matured)
                dflag = "drift" in latest["flags"] or bool(st["live"].get("degraded"))
                drift = dict(status="drift_flagged" if dflag else "no_drift_flag", max_shift=max(latest["shifts"]), threshold=1, live_degraded=bool(st["live"].get("degraded")),
                             explanation="Largest standardized feature shift (latest 84 vs earlier 1596 rows) against the engine's threshold of 1; also flags degraded live Brier.",
                             shifts=latest["shifts"], source="versions.body.shifts")
                vp = versions[-1]["vs_previous"]
                if len(versions) >= 2 and vp and vp["comparable_same_observations"]:
                    a_, b_ = vp["selected_value_before"], vp["selected_value_after"]
                    trend = dict(status="improving" if b_ < a_ else "deteriorating" if b_ > a_ else "unchanged", basis="Selected-candidate Brier on identical final-fold observations.")
                else:
                    trend = dict(status=None, basis=f"Insufficient history: {len(versions)} version(s) fitted; a trend needs two on comparable observations.")
                evaluations = ml_evaluations(mid, vers, forecasts, outcomes)
                mistakes = ml_mistakes(vers, forecasts, outcomes)
                predictions[mid] = ml_predictions(asset, forecasts, outcomes)
                freshness = dict(state="fresh" if stt_age is not None and stt_age <= 75 * 60 else "stale", as_of=(ml["status"] or {}).get("asof"), age_seconds=stt_age)
                sources = [dict(kind="sqlite", ref="trackb-ml/state/research.sqlite", tables=["versions", "forecasts", "outcomes", "runs"]),
                           dict(kind="status", ref="trackb-ml/state/status.json"), dict(kind="design", ref="trackb-ml/ml/design.json")]
                validation_stage = "prospective_shadow"
        elif d["adapter"] == "structure_engine":
            import structure
            part = structure.build(d, struct, now) if struct else None
            if not part:
                data_available = False
                lifecycle_id, lifecycle_why = "awaiting_data", "The structure engine has not published this model (engine not readable or item missing)."
            else:
                primary, versions, evaluations, mistakes = part["primary"], part["versions"], part["evaluations"], part["mistakes"]
                operational, evidence, drift, trend, freshness = part["operational"], part["evidence"], part["drift"], part["trend"], part["freshness"]
                last_train, last_eval, training_n, eval_n, sources = part["last_train"], part["last_eval"], part["training_n"], part["eval_n"], part["sources"]
                predictions[mid] = part["predictions"]
                profile["target"] = part["target"]
                validation_stage = "prospective_shadow"
        elif d["adapter"] == "validation":
            vd = build_validation(validation_raw, now)
            if vd["state"] != "ok":
                data_available = False
            else:
                phase = vd["timing"]["phase"]
                fin = vd["final"]
                lifecycle_id = ("independently_validated" if fin and fin.get("status") == "passed" else "rejected" if fin else
                                "awaiting_independent_validation" if phase == "before_start" else "under_independent_validation")
                lifecycle_why = {"awaiting_independent_validation": f"Protocol clock: the first holdout forecast is issued {vd['timing']['start']}. Only coverage diagnostics exist before then.",
                                 "under_independent_validation": "The holdout window is open; performance remains sealed until the final deadline.",
                                 "independently_validated": "The authorized final evaluation passed the locked criteria (review only; promotion is false).",
                                 "rejected": "The authorized final evaluation did not meet the locked criteria."}[lifecycle_id]
                evidence = dict(level="independent_final" if fin else "independent_pending", label="Independent frozen validation", independent=True,
                                explanation="Final evaluation published." if fin else "Sealed: no performance exists yet that this dashboard may show.")
                pst = vd["pipeline"]
                operational = dict(state="stale" if pst["stale"] else "failed" if pst.get("status") == "error" else "healthy" if pst.get("status") in ("waiting", "insufficient coverage") else "unknown",
                                   explanation=f"Validation pipeline status '{pst.get('status')}', last run {pst.get('last_run')}.", as_of=pst.get("last_run"))
                primary = dict(value=None, baseline_name="Training event frequency", baseline_value=None, delta=None, relative=None, interval95=None, verdict="sealed",
                               verdict_label=verdict_label("sealed"), status="sealed", comparator="frequency", scope="Independent, prospective", as_of=None,
                               evidence_tier="independent_prospective", sealed=True)
                cutoff = ((validation_raw.get("locked") or {}).get("assets", {}).get("BTC") or {}).get("cutoff")
                versions = [dict(version="frozen-2026-12-24", parent_version=None, created_at=cutoff,
                                 change_summary="Single final fit on all matured development labels through the cutoff; model, thresholds and protocol locked and hashed.",
                                 reason="Frozen for independent validation after seven-day volatility retained its reference role (Large-move-report.md).",
                                 features_added=[], features_removed=[], feature_change_note="Single feature: seven-day volatility.", config_changes=[], performance=None,
                                 vs_previous=None, decision="frozen_for_validation", decision_reason=["Locked before any holdout observation."], selected_for_research=True,
                                 current=True, derived=False, source="track-b-validation/locked_move.json", model_sha256=vd["model"]["model_sha256"])]
                evaluations = [dict(id="ml-frozen-vol7-move:independent", kind="independent_prospective", label="Independent holdout (sealed)", version="frozen-2026-12-24",
                                    at=pst["last_run"], is_future_performance=True, evidence_tier="independent_prospective", sealed=True, status=vd["stage"], coverage=vd["coverage"],
                                    note="Interim performance is intentionally withheld; only coverage is shown.")]
                mistakes = dict(state="sealed", ladder=LADDER, patterns=[], corrections=[], matured=0, pending=0,
                                note="Predictions and errors are sealed by the validation protocol until the final evaluation.")
                last_eval = pst["last_run"]
                freshness = dict(state="stale" if pst["stale"] else "fresh", as_of=pst.get("last_run"), age_seconds=pst.get("age_seconds"))
                eval_n = vd["coverage"]["matched_pairs"]
                validation_stage = {"before_start": "awaiting_first_issue", "in_progress": "collecting"}.get(phase, "final")
                sources = [dict(kind="status", ref="track-b-validation/validation_local/status.json"), dict(kind="protocol", ref="track-b-validation/holdout_protocol.json"),
                           dict(kind="locked_model", ref="track-b-validation/locked_move.json")]
                relations["related_models"].append(dict(id="regime-large-move-state", relation="Reference selected for validation",
                                                        note="The Large-move report retained seven-day volatility as the reference for fresh-data validation."))
        if mid == "regime-large-move-state":
            relations["related_models"].append(dict(id="ml-frozen-vol7-move", relation="Its retained reference was frozen for independent validation"))
        if mid == "stat-volatility-horizon":
            relations["related_models"].append(dict(id="stat-response", relation="Shares the v1 forecast target and issue times (explicit in Challenger-report.md)"))
        if mid == "stat-response" and len(versions) > 1:
            relations["subsequent_versions"] = [v["version"] for v in versions[1:]]
        for v in versions[1:]:
            relations["previous_versions"].append(v["parent_version"]) if v.get("parent_version") else None
        detail.update(
            profile=dict(profile, created_at=versions[0]["created_at"] if versions else None, last_modified_at=versions[-1]["created_at"] if versions else None),
            methodology=method, status=dict(lifecycle=dict(id=lifecycle_id, explanation=lifecycle_why, evidence_source=d["lifecycle_sources"]), operational=operational, evidence=evidence),
            primary_metric=dict(pm, current=primary), performance=dict(primary=primary, reference_scores=evaluations[0].get("reference_scores") if evaluations and evaluations[0].get("reference_scores") else None),
            versions=versions, evaluations=evaluations, mistakes=mistakes or dict(state="not_available", ladder=LADDER, patterns=[], corrections=[], matured=0, pending=0, note="No data."),
            relations=relations, sources=sources, data_available=data_available, drift=drift, trend=trend, freshness=freshness, validation_stage=validation_stage)
        rows.append(dict(
            id=mid, name=d["name"], family=d["family"], family_name=fam_name[d["family"]], subfamily=d["subfamily"], subfamily_name=sub_name[d["subfamily"]],
            version=versions[-1]["version"] if versions else None, assets=d["assets"], timeframe=d["timeframe"], horizon=d["horizon"], target=profile["target"],
            lifecycle=lifecycle_id, operational=operational["state"], evidence_level=evidence["level"], training_n=training_n, evaluation_n=eval_n,
            primary_metric=dict(id=pm["id"], name=pm["name"], direction=pm["direction"], value=(primary or {}).get("value"), delta=(primary or {}).get("delta"),
                                relative=(primary or {}).get("relative"), interval95=(primary or {}).get("interval95"), baseline_name=d["baseline_name"],
                                baseline_value=(primary or {}).get("baseline_value"), verdict=(primary or {}).get("verdict"), status=(primary or {}).get("status")),
            last_training_at=last_train, last_evaluation_at=last_eval, freshness=freshness, drift_status=drift["status"], trend=trend["status"],
            evaluation_types=d.get("evaluation_types", []), validation_stage=validation_stage, data_available=data_available,
            versions_count=len(versions), evaluations_count=len(evaluations)))
        details[mid] = detail
    return rows, details, predictions
