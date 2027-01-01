"""Read-only publication of the failure-driven correction record (additive block inside learning.json)."""
import json

from evolution import context as ctxmod


def _j(x):
    try:
        return json.loads(x)
    except (TypeError, ValueError):
        return None


def _iso(ms, fn):
    return fn(ms) if ms else None


def correction_doc(db, now, iso):
    fails = [dict(analysis_id=r["analysis_id"], candidate_id=r["candidate_id"], model_id=r["model_id"], parent_version=r["parent_version"],
                  failure_class=r["failure_class"], stage=r["stage"], evidence_kind=r["evidence_kind"], policy=r["policy"], recorded_at=iso(r["created_ms"]),
                  detail=_j(r["detail"]), recommended=_j(r["recommended"]))
             for r in db.execute("SELECT * FROM failure_analyses ORDER BY created_ms DESC LIMIT 200")]
    exps = [dict(experiment_id=r["experiment_id"], candidate_id=r["candidate_id"], model_id=r["model_id"], parent_version=r["parent_version"],
                 config_hash=r["config_hash"], hypothesis_key=r["hypothesis_key"], regime_key=r["regime_key"], epoch=r["epoch"], evidence_digest=r["evidence_digest"],
                 labeled_total=r["labeled_total"], training_cutoff=iso(r["training_cutoff_ms"]), origin=r["origin"], proposal_id=r["proposal_id"],
                 strategy=r["strategy"], verdict=r["verdict"], status=r["status"], created_at=iso(r["created_ms"]))
            for r in db.execute("""SELECT e.*, c.strategy, c.verdict, c.status FROM experiment_registry e JOIN candidates c USING(candidate_id)
                                   ORDER BY e.created_ms DESC LIMIT 300""")]
    links = [dict(candidate_id=r["candidate_id"], follows=r["follows_candidate_id"], analysis_id=r["analysis_id"], mechanism=r["mechanism"], depth=r["depth"],
                  created_at=iso(r["created_ms"])) for r in db.execute("SELECT * FROM followup_links ORDER BY created_ms DESC LIMIT 200")]
    pauses = [dict(pause_id=r["pause_id"], model_id=r["model_id"], version=r["version"], reason_class=r["reason_class"], reason=r["reason"],
                   labeled_total_at_opening=r["labeled_total"], condition=_j(r["reconsideration"]), opened_at=iso(r["opened_ms"]),
                   opened_ms=r["opened_ms"]) for r in db.execute("SELECT * FROM research_pauses ORDER BY opened_ms DESC LIMIT 100")]
    ctx = [dict(memory_id=r["memory_id"], candidate_id=r["candidate_id"], config_hash=r["config_hash"], labeled_total=r["labeled_total"],
                regime_key=ctxmod.key(_j(r["regime_context"])), context=_j(r["regime_context"]))
           for r in db.execute("SELECT mc.*, m.candidate_id FROM memory_context mc JOIN research_memory m USING(memory_id) ORDER BY mc.recorded_ms DESC LIMIT 300")]
    by_class = {}
    for f in fails:
        by_class[f["failure_class"]] = by_class.get(f["failure_class"], 0) + 1
    return dict(policy="correction-policy-v1", failures=fails, failures_by_class=by_class, experiments=exps, followups=links, pauses=pauses, memory_context=ctx,
                note="Failure analyses are built only from stored screen, walk-forward and prospective evidence. Historical results prioritise research; "
                     "they never confirm an improvement.")
