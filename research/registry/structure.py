"""Adapter for the market-structure research engine (trackb-structure).

Uses the engine's own registry.json (current version, selection, reasons, live counters, test-fold scores) and a
read-only view of its SQLite ledger for version history and issued forecasts. Nothing is recomputed beyond simple
differences of stored scores."""
from sources import BAR, age_seconds, iso
from compose import LADDER, NOT_RECORDED, rel, verdict_label

REASON_TEXT = {
    "bias": "Absolute mean probability bias exceeded 0.05.",
    "offsets": "The candidate did not beat the baseline on both alternating final offsets.",
    "weak_vs_coin": "The candidate did not beat the 50% baseline by at least 0.001 Brier on the first two folds and the last.",
    "weak_vs_direction": "The candidate did not beat the candle-direction baseline by at least 0.001 Brier on the first two folds and the last.",
    "weak_vs_frequency": "The candidate did not beat the unconditional frequency by at least 0.001 Brier on the first two folds and the last.",
    "support": "Fewer than 30 events were available in the final fold.",
}


def reason_text(code):
    return REASON_TEXT.get(code, f"Engine reason code '{code}'. {NOT_RECORDED}")


def health_state(reg, health, now):
    gen = (reg or {}).get("generated_at")
    age = age_seconds(gen, now)
    if age is None:
        return dict(state="unknown", explanation="The engine registry has no readable generation time.", as_of=None, age_seconds=None)
    if (health or {}).get("status") not in (None, "ok"):
        return dict(state="failed", explanation=f"Engine health reports '{health.get('status')}'.", as_of=gen, age_seconds=age)
    if age <= 80 * 60:
        return dict(state="healthy", explanation=f"Engine registry published {int(age // 60)} min ago (hourly cadence).", as_of=gen, age_seconds=age)
    if age <= 3 * 3600:
        return dict(state="delayed", explanation=f"Engine registry is {int(age // 60)} min old; an hourly cycle is missing.", as_of=gen, age_seconds=age)
    return dict(state="stale", explanation=f"Engine registry is {int(age // 3600)} h old. An old file is not evidence of health.", as_of=gen, age_seconds=age)


def build(d, st, now):
    """Return the parts of a model record for one engine item, or None when the engine has no such item."""
    reg = (st or {}).get("registry") or {}
    item = next((i for i in reg.get("items", []) if i.get("id") == d["engine_id"]), None)
    if not item:
        return None
    eid = d["engine_id"]
    vers = [v for v in st["versions"] if v["id"] == eid]
    forecasts = [f for f in st["forecasts"] if f["id"] == eid]
    scores = {s["i_"]: s for s in st["scores"] if s["id"] == eid}
    hist = item.get("historical") or {}
    cand = item.get("candidate")
    cv = (hist.get(cand) or {}).get("brier")
    bv = (hist.get("direction") or {}).get("brier")
    delta = cv - bv if cv is not None and bv is not None else None
    reasons = item.get("reasons") or []
    meets = item.get("selected") != "direction"
    status = None if delta is None else ("better" if delta < 0 else "worse")
    primary = dict(value=cv, baseline_name="Candle direction", baseline_value=bv, delta=delta, relative=rel(delta, bv), interval95=None,
                   verdict=None if status is None else f"{status}_point_estimate", verdict_label=("" if status is None else verdict_label(f"{status}_point_estimate")),
                   status=status, comparator="direction", candidate=cand, scope=f"Final walk-forward fold, version {item.get('version')}, candidate '{cand}'",
                   as_of=reg.get("generated_at"), evidence_tier="walk_forward", meets_acceptance=meets, required_improvement=0.001)
    versions, evaluations = [], []
    for k, v in enumerate(vers):
        fit = v["fit"]
        reasons_v = fit.get("reasons") or []
        current = v["v"] == item.get("version")
        rank = fit.get("ranking") or {}
        perf = dict(metric="brier", challenger=fit.get("challenger"), challenger_value=rank.get(fit.get("challenger")), baseline_frequency=rank.get("direction"),
                    selected=fit.get("selected"), validation_ranking_note="Mean Brier over the two validation folds")
        if current and cv is not None:
            perf.update(challenger_value=cv, baseline_frequency=bv, validation_ranking_note="Final walk-forward test fold")
        versions.append(dict(
            version=v["v"], parent_version=v["v"] - 1 if v["v"] > 1 else None, created_at=iso(v["created"]),
            change_summary=f"Refit on {fit.get('n')} eligible rows through slot {iso(int(fit['last']) * BAR) if fit.get('last') is not None else NOT_RECORDED}.",
            reason=NOT_RECORDED if k else "Initial fit", features_added=[], features_removed=[], feature_change_note="No feature changes are recorded between versions.",
            config_changes=[], performance=perf, vs_previous=None,
            decision="baseline_retained" if fit.get("selected") == "direction" else "candidate_selected_for_research",
            decision_reason=[reason_text(r) for r in reasons_v] or ["All acceptance criteria were met."],
            selected_for_research=fit.get("selected"), challenger=fit.get("challenger"), flags=reasons_v, training_digest=fit.get("digest"),
            eligible_rows=fit.get("n"), current=current, derived=False, source="trackb-structure/state/structure.sqlite:versions"))
        evaluations.append(dict(id=f"{d['id']}:v{v['v']}:training", kind="training_run", label="Training run", version=v["v"], at=iso(v["created"]), is_future_performance=False,
                                evidence_tier="training", summary=dict(eligible_rows=fit.get("n"), training_digest=fit.get("digest")), source="versions"))
        if current:
            evaluations.append(dict(
                id=f"{d['id']}:v{v['v']}:walk_forward", kind="walk_forward", label="Walk-forward evaluation (3 folds)", version=v["v"], at=reg.get("generated_at") or iso(v["created"]),
                is_future_performance=False, evidence_tier="walk_forward", metric_id="brier", candidate=cand, baseline="direction", candidate_value=cv, baseline_value=bv,
                sample_size=168, event_support=item.get("event_support"),
                contrasts={f"vs_{b}": dict(delta=(hist[cand]["brier"] - hist[b]["brier"]), interval95=None,
                                           verdict="better_point_estimate" if hist[cand]["brier"] < hist[b]["brier"] else "worse_point_estimate")
                           for b in ("direction", "frequency", "coin") if cand in hist and b in hist},
                reference_scores={k2: m["brier"] for k2, m in hist.items() if isinstance(m, dict) and "brier" in m},
                decision=dict(outcome="baseline_retained" if not meets else "candidate_selected", text="; ".join(reason_text(r) for r in reasons) or "All criteria met."),
                flags=reasons, promotion=False, source="registry.json"))
    live = item.get("live") or {}
    matured = [f for f in forecasts if f["i_"] in scores]
    evaluations.append(dict(id=f"{d['id']}:prospective", kind="prospective", label="Live shadow forecasts", version=item.get("version"),
                            at=iso(max([f["issued"] for f in forecasts], default=vers[-1]["created"] if vers else 0)) if (forecasts or vers) else reg.get("generated_at"),
                            is_future_performance=True, evidence_tier="prospective_shadow",
                            summary=dict(issued=live.get("issued"), scored=live.get("scored"), unresolved=live.get("unresolved")),
                            note="No forecast has matured yet; no live performance exists." if not live.get("scored") else "Live matured shadow forecasts.", source="registry.json:live"))
    evaluations.sort(key=lambda e: e["at"] or "", reverse=True)
    # mistakes
    m = dict(ladder=LADDER, matured=len(matured), pending=len(forecasts) - len(matured), patterns=[], corrections=[])
    if matured:
        errs = []
        fu = fd = 0
        for f in matured:
            p = f["p"].get(f["choice"])
            y = scores[f["i_"]]["y"]
            if p is None:
                continue
            errs.append(p - y)
            fu += p > .5 and not y
            fd += p <= .5 and bool(y)
        m.update(state="available", observed=dict(n=len(errs), false_up=int(fu), false_down=int(fd), mean_error=(sum(errs) / len(errs)) if errs else None,
                                                  brier_selected=live.get("selected_brier"), brier_baseline=None, scope="Live matured shadow forecasts (genuine out-of-sample)"))
    else:
        m.update(state="no_matured_predictions", observed=None, note="No forecast has matured yet, so no live prediction error exists. Nothing is estimated.")
    for r in reasons:
        m["patterns"].append(dict(id=f"reason:{r}", kind="candidate_failure_flag", description=reason_text(r), first_seen_version=item.get("version"), stage=1,
                                  stage_label=LADDER[0]["label"], explanation=NOT_RECORDED, source="registry.json:reasons"))
    preds = []
    for f in forecasts:
        y = scores.get(f["i_"])
        p = f["p"].get(f["choice"])
        rec = dict(id=f"{d['engine_id']}:{f['i_']}", asset=d["engine_asset"], slot_open=iso(f["i_"] * BAR), issued_at=iso(f["issued"]), version=f["v"], choice=f["choice"],
                   probabilities=f["p"], selected_probability=p, call=None if p is None else "up" if p > .5 else "down", confidence=None if p is None else max(p, 1 - p),
                   target_window_start=iso((f["i_"] + 2) * BAR), target_window_end=iso((f["i_"] + 4) * BAR), matures_at=iso((f["i_"] + 4) * BAR),
                   status="matured" if y else "pending", outcome=y["y"] if y else None, losses=None, error=None, correct=None, error_type=None)
        if y and p is not None:
            rec.update(error=p - y["y"], correct=(p > .5) == bool(y["y"]), error_type=("false_up" if p > .5 and not y["y"] else "false_down" if p <= .5 and y["y"] else None))
        preds.append(rec)
    preds.sort(key=lambda r: r["slot_open"], reverse=True)
    health = health_state(reg, st.get("health"), now)
    scored = live.get("scored") or 0
    flagged_drift = "drift" in reasons
    last_train = iso(vers[-1]["created"]) if vers else None
    return dict(
        primary=primary, versions=versions, evaluations=evaluations, mistakes=m, predictions=preds, operational=dict(state=health["state"], explanation=health["explanation"], as_of=health["as_of"]),
        evidence=dict(level="prospective_live_insufficient" if scored < 84 else "prospective_live_limited", label="Walk-forward plus live shadow forecasts", independent=False, matured_live=scored,
                      explanation=f"Walk-forward results exist. {scored} live forecast(s) have matured; none is independent validation."),
        drift=dict(status="drift_flagged" if flagged_drift else "no_drift_flag", explanation="From the engine's own reason codes.", source="registry.json:reasons"),
        trend=dict(status=None, basis=f"Insufficient history: {len(versions)} version(s) fitted; a trend needs two on comparable observations."),
        freshness=dict(state="fresh" if health["state"] == "healthy" else "stale", as_of=reg.get("generated_at"), age_seconds=health["age_seconds"]),
        last_train=last_train, last_eval=reg.get("generated_at"), training_n=1680, eval_n=168, event_support=item.get("event_support"), eligible=item.get("eligible"),
        sources=[dict(kind="registry", ref="trackb-structure/state/registry.json"), dict(kind="sqlite", ref="trackb-structure/state/structure.sqlite", tables=["versions", "forecasts", "scores"]),
                 dict(kind="protocol", ref="trackb-structure/protocol_structure.json")],
        target=f"{item.get('target')} ({item.get('family')} family)")
