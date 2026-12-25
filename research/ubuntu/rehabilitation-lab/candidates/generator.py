"""Bounded, memory-aware candidate generation. Never touches the parent; only emits configurations."""
from candidates import hypotheses
from candidates.library import validate
from configuration import SOFTWARE_VERSION, DAY, REFIT
from knowledge import memory
from stats import digest


def config_hash(spec):
    return digest(spec)[:32]


def candidate_id(model_id, parent_version, spec, cutoff_ms):
    return "R-" + digest([model_id, parent_version, spec, cutoff_ms])[:12]


def plan(db, stream, diagnoses, proto, now, cutoff_ms, created_today, existing_hashes, cycle_budget=None):
    """Select up to the per-parent budget of (diagnosis, intervention, params, memory) in priority order.

    Order: memory score (confirmed helpers first, failed-under-same-conditions blocked), then diagnosis strength, then the
    diagnosis' own intervention order. One slot is kept for the first untried intervention so exploration is never starved."""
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
            if (h in seen) or (h in existing_hashes):
                continue
            seen.add(h)
            m = memory.consult(db, now, stream.family, stream.asset, diag["code"], intervention, regime, len(stream.labeled))
            if not m["allowed"]:
                blocked.append(dict(strategy=intervention, weakness=diag["code"], reason=m["reason"]))
                continue
            options.append(dict(diagnosis=diag, spec=spec, hash=h, memory=m,
                                sort=(-m["score"], 0 if diag["evidence_status"] == "SUPPORTED" else 1, rank, pos)))
    options.sort(key=lambda o: o["sort"])
    chosen = options[:room]
    untried = next((o for o in options if o["memory"]["score"] == 0.0 and "no prior evidence" in o["memory"]["reason"]), None)
    if untried and untried not in chosen and chosen:
        chosen[-1] = untried
    return chosen, ("planned" if chosen else "no supported intervention remains for this diagnosis"), blocked


def materialize(stream, option, proto, now, cutoff_ms, sibling_index, family_size, cycle_id):
    spec = option["spec"]
    hyp = hypotheses.build(stream, option["diagnosis"], spec["strategy"], spec["params"], proto, now)
    cid = candidate_id(stream.model_id, stream.version, spec, cutoff_ms)
    deps = dict(source=stream.source, stream_key=stream.key, parent_version=stream.version, feature_vector=stream.opps[-1].x is not None
                if stream.opps else False, refit=spec["strategy"] in REFIT, protocol=proto["version"])
    return dict(candidate_id=cid, cycle_id=cycle_id, hypothesis=hyp, model_id=stream.model_id, parent_version=stream.version,
                strategy=spec["strategy"], config=spec, config_hash=option["hash"], training_cutoff_ms=cutoff_ms,
                data_dependencies=deps, software=SOFTWARE_VERSION, seed=digest([cid, "seed"])[:16], family_size=family_size,
                sibling_index=sibling_index, memory=option["memory"], diagnosis_id=option["diagnosis"]["diagnosis_id"],
                weakness=option["diagnosis"]["code"], regime=option["diagnosis"].get("affected_regime"))
