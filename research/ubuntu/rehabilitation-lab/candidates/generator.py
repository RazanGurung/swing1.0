"""Bounded, memory-aware candidate generation. Never touches the parent; only emits configurations."""
from candidates import hypotheses
from candidates.library import validate
from configuration import SOFTWARE_VERSION, DAY, REFIT
from evolution import context as ctxmod
from knowledge import memory
from stats import digest


def config_hash(spec):
    return digest(spec)[:32]


def candidate_id(model_id, parent_version, spec, cutoff_ms):
    return "R-" + digest([model_id, parent_version, spec, cutoff_ms])[:12]


def plan(db, stream, diagnoses, proto, now, cutoff_ms, created_today, existing_hashes, cycle_budget=None, active_hashes=None, labeled_total=None, followups=()):
    """Select up to the per-parent budget of (diagnosis, intervention, params, memory) in priority order.

    Order: memory score (confirmed helpers first, failed-under-same-conditions blocked), then diagnosis strength, then the
    diagnosis' own intervention order. One slot is kept for the first untried intervention so exploration is never starved.

    Duplicate handling (Finding B): a configuration is only skipped outright while an identical one is still ACTIVE (`active_hashes`). A configuration
    that already ended is judged by the research memory, which keys on the exact configuration and reconsiders it when the evidence, the elapsed
    time, the asset or a comparable market condition has genuinely changed. `existing_hashes` keeps the old unconditional behaviour for callers
    that do not pass `active_hashes`. `followups` are evidence-justified variants (evolution.followup) offered after the catalogue."""
    budget = proto["candidate_budget"]
    room = min(cycle_budget or budget["max_per_parent_per_cycle"], budget["max_new_per_day"] - created_today)
    if room <= 0:
        return [], ("daily candidate budget exhausted" if budget["max_new_per_day"] - created_today <= 0 else "no cycle budget"), []
    options, seen, blocked = [], set(), []
    for rank, diag in enumerate(diagnoses):
        regime = diag.get("affected_regime")
        for pos, intervention in enumerate(diag["interventions"]):
            params = hypotheses.intervention_params(intervention, diag)
            if params is None or (intervention in REFIT and not stream.refit_supported):
                continue
            spec = validate({"strategy": intervention, "params": params})
            h = config_hash(spec)
            if h in seen:
                continue
            if active_hashes is None:
                if h in existing_hashes:
                    continue
            elif h in active_hashes:
                seen.add(h)
                blocked.append(dict(strategy=intervention, weakness=diag["code"], reason="an identical configuration is still active for this parent", kind="DUPLICATE_ACTIVE"))
                continue
            seen.add(h)
            m = memory.consult(db, now, stream.family, stream.asset, diag["code"], intervention, regime, len(stream.labeled),
                               **(dict(config_hash=h, labeled_total=labeled_total, context=ctxmod.from_diagnosis(diag, None), model_id=stream.model_id,
                                     parent_version=stream.version) if active_hashes is not None else {}))
            if not m["allowed"]:
                blocked.append(dict(strategy=intervention, weakness=diag["code"], reason=m["reason"], kind="MEMORY_BLOCKED", notes=m.get("notes", [])))
                continue
            options.append(dict(diagnosis=diag, spec=spec, hash=h, memory=m, origin="CATALOGUE",
                                sort=(-m["score"], 0 if diag["evidence_status"] == "SUPPORTED" else 1, rank, pos)))
    for k, fu in enumerate(followups or ()):
        diag = next((d for d in diagnoses if d["diagnosis_id"] == fu["diagnosis_id"]), None) or (diagnoses[0] if diagnoses else None)
        if diag is None:
            continue
        spec = validate(fu["spec"])
        h = config_hash(spec)
        if h in seen or (active_hashes is not None and h in active_hashes):
            continue
        seen.add(h)
        m = memory.consult(db, now, stream.family, stream.asset, diag["code"], spec["strategy"], diag.get("affected_regime"), len(stream.labeled),
                           config_hash=h, labeled_total=labeled_total, context=ctxmod.from_diagnosis(diag, None), model_id=stream.model_id,
                           parent_version=stream.version)
        if not m["allowed"]:
            blocked.append(dict(strategy=spec["strategy"], weakness=diag["code"], reason=m["reason"], kind="MEMORY_BLOCKED", notes=m.get("notes", [])))
            continue
        options.append(dict(diagnosis=diag, spec=spec, hash=h, memory=m, origin="FOLLOW_UP",
                            follow=dict(analysis_id=fu["analysis_id"], follows_candidate_id=fu["follows_candidate_id"], mechanism=fu["mechanism"],
                                        distinguishes=fu.get("distinguishes"), depth=fu["depth"]),
                            sort=(-m["score"], 1, 10_000, k)))
    options.sort(key=lambda o: o["sort"])
    chosen = options[:room]
    untried = next((o for o in options if o["memory"]["score"] == 0.0 and "no prior evidence" in o["memory"]["reason"]), None)
    if untried and untried not in chosen and chosen:
        chosen[-1] = untried
    if chosen:
        return chosen, "planned", blocked
    if blocked and all(b.get("kind") in ("MEMORY_BLOCKED", "DUPLICATE_ACTIVE") for b in blocked):
        return chosen, ("no new information: every eligible configuration already ran under equivalent evidence and conditions, "
                        "or is still running (" + "; ".join(sorted({b["reason"] for b in blocked})[:2]) + ")"), blocked
    return chosen, "no approved intervention exists for this diagnosis", blocked


def materialize(stream, option, proto, now, cutoff_ms, sibling_index, family_size, cycle_id):
    spec = option["spec"]
    hyp = hypotheses.build(stream, option["diagnosis"], spec["strategy"], spec["params"], proto, now)
    cid = candidate_id(stream.model_id, stream.version, spec, cutoff_ms)
    if option.get("origin") == "FOLLOW_UP":
        fo = option["follow"]
    else:
        fo = None
    deps = dict(source=stream.source, stream_key=stream.key, parent_version=stream.version, feature_vector=stream.opps[-1].x is not None
                if stream.opps else False, refit=spec["strategy"] in REFIT, protocol=proto["version"])
    if fo:
        deps["follow_up"] = dict(of=fo["follows_candidate_id"], mechanism=fo["mechanism"], analysis_id=fo["analysis_id"], depth=fo["depth"])
    return dict(candidate_id=cid, cycle_id=cycle_id, hypothesis=hyp, model_id=stream.model_id, parent_version=stream.version,
                strategy=spec["strategy"], config=spec, config_hash=option["hash"], training_cutoff_ms=cutoff_ms,
                data_dependencies=deps, software=SOFTWARE_VERSION, seed=digest([cid, "seed"])[:16], family_size=family_size,
                sibling_index=sibling_index, memory=option["memory"], diagnosis_id=option["diagnosis"]["diagnosis_id"],
                weakness=option["diagnosis"]["code"], regime=option["diagnosis"].get("affected_regime"))
