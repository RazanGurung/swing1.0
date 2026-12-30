"""Rehabilitation lifecycle reconciliation: the rehabilitation engine's own cycles read, read-only, into the shared lifecycle vocabulary and into one standing per model, so that a correction
experiment that concerns a model is never requested while the rehabilitation engine's own cooldown, cycle limit or open cycle says it must wait.

The rehabilitation engine keeps its own states and its own failure memory; nothing here copies or edits them. The cooldown, the cycle limit and which outcomes count as a scientific failure are READ
from the rehabilitation engine's frozen protocol and correction policy files; the only thing restated here is the mapping from its words to the shared words, and a test compares that mapping
with the engine's source so that a changed word is noticed."""
import json
from pathlib import Path

from .. import db as DB
from . import contract as K

UBUNTU = Path(__file__).resolve().parents[3]
DAY = 86_400_000

# rehabilitation stage -> (shared phase, outcome); 'CLOSED' is read together with the cycle outcome
STAGES = {
    "MONITORING": ("OBSERVATION", None), "UNDERPERFORMANCE_DETECTED": ("PATTERN_DETECTED", None), "ELIGIBILITY_CHECK": ("PATTERN_DETECTED", None), "FAILURE_DIAGNOSIS": ("RESEARCH_QUESTION_CREATED", None),
    "IMPROVEMENT_HYPOTHESIS": ("HYPOTHESIS_GENERATED", None), "CANDIDATE_GENERATION": ("PROPOSAL_CREATED", None), "HISTORICAL_BACKTEST": ("HISTORICAL_SCREEN", None), "WALK_FORWARD": ("WALK_FORWARD", None),
    "SHADOW_TEST": ("PROSPECTIVE_SHADOW", None), "INDEPENDENT_COMPARISON": ("INDEPENDENT_REVIEW", None), "PROMOTION_OR_REJECTION": ("VALIDATED_OR_REJECTED", None),
    "KNOWLEDGE_RETENTION": ("VALIDATED_OR_REJECTED", None),
}
SCIENTIFIC_OUTCOMES = ("REHABILITATION_REJECTED", "NO_MEASURABLE_IMPROVEMENT", "DEGRADED", "HISTORICAL_SCREEN_FAILED", "WALK_FORWARD_FAILED", "NO_CONFIRMED_IMPROVEMENT")
CLOSED_OUTCOME = {
    "REHABILITATION_SUCCESSFUL": None, "REHABILITATION_REJECTED": "REJECTED", "NO_MEASURABLE_IMPROVEMENT": "NO_BEHAVIORAL_EFFECT", "DEGRADED": "FAILED", "HISTORICAL_SCREEN_FAILED": "REJECTED",
    "WALK_FORWARD_FAILED": "REJECTED", "NO_CONFIRMED_IMPROVEMENT": "REJECTED", "INSUFFICIENT_EVIDENCE": "MISSING_EVIDENCE", "INCONCLUSIVE": "MISSING_EVIDENCE", "NO_SUPPORTED_DIAGNOSIS": "MISSING_EVIDENCE",
    "NO_ALLOWED_INTERVENTION": "MISSING_CAPABILITY", "NO_NEW_INFORMATION": "DEFERRED", "INTEGRITY_FAILURE": "INCOMPATIBLE",
}


def reading(stage, outcome=None):
    """The shared reading of one rehabilitation cycle state. An unknown word is UNMAPPED."""
    if stage == "CLOSED":
        if outcome not in CLOSED_OUTCOME:
            return dict(system="REHAB_CYCLE", state=f"CLOSED/{outcome}", phase="UNMAPPED", outcome=None, version=K.VERSION)
        return dict(system="REHAB_CYCLE", state=f"CLOSED/{outcome}", phase="VALIDATED_OR_REJECTED", outcome=CLOSED_OUTCOME[outcome], version=K.VERSION)
    hit = STAGES.get(stage)
    if hit is None:
        return dict(system="REHAB_CYCLE", state=stage, phase="UNMAPPED", outcome=None, version=K.VERSION)
    return dict(system="REHAB_CYCLE", state=stage, phase=hit[0], outcome=hit[1], version=K.VERSION)


def rules(directory=None):
    """The cooldown, the cycle limit and the failure classes, read from the rehabilitation engine's own frozen files."""
    d = Path(directory) if directory else UBUNTU / "rehabilitation-lab" / "protocols"
    proto = json.loads((d / "protocol_v1.json").read_text(encoding="utf-8"))
    policy = json.loads((d / "correction_policy_v1.json").read_text(encoding="utf-8"))
    b = proto["candidate_budget"]
    return dict(cooldown_ms=int(b["cooldown_days_after_failure"]) * DAY, max_cycles_per_parent=int(b["max_cycles_per_parent"]), max_candidates_per_parent_per_cycle=int(b["max_per_parent_per_cycle"]),
                counts_toward_pause=list(policy["counts_toward_repeated_failure_pause"]))


def standings(db_path, now, rule=None):
    """{model_id: standing}. Opened read-only; a missing or unreadable database is reported, never guessed."""
    rule = rule or rules()
    if not Path(db_path).exists():
        return dict(available=True, reason="the rehabilitation engine has no database here, so it holds no cycle, cooldown or limit for any model", models={})
    try:
        db = DB.open_db(db_path, readonly=True)
        rows = db.execute("SELECT cycle_id,model_id,version,stage,status,started_ms,completed_ms,outcome FROM rehabilitation_cycles ORDER BY started_ms,cycle_id").fetchall()
        try:
            meta = {r["model_id"]: dict(asset=r["asset"], family=r["family"]) for r in db.execute("SELECT model_id,asset,family FROM models")}
        except Exception:                                                       # noqa: BLE001 - the models table is optional here; without it a model's asset is simply unknown
            meta = {}
        db.close()
    except Exception as e:                                                      # noqa: BLE001 - any failure to read is one explicit condition
        return dict(available=False, reason=f"{type(e).__name__}: {e}", models={})
    by = {}
    for r in rows:
        by.setdefault(r["model_id"], []).append(r)
    out = {}
    for m, cs in by.items():
        closed = [c for c in cs if c["stage"] == "CLOSED"]
        failed = [c for c in closed if c["outcome"] in SCIENTIFIC_OUTCOMES and "SCIENTIFIC_FAILURE" in rule["counts_toward_pause"]]
        last = max((c["completed_ms"] or 0 for c in failed), default=0)
        cooling = last + rule["cooldown_ms"] if failed and last else None
        reasons = []
        if any(c["stage"] != "CLOSED" for c in cs):
            reasons.append("a rehabilitation cycle for this model is still open")
        if cooling and now < cooling:
            reasons.append(f"cooling down after a scientific failure until {cooling}")
        if len(cs) >= rule["max_cycles_per_parent"]:
            reasons.append(f"{len(cs)} cycles already used of {rule['max_cycles_per_parent']}")
        out[m] = dict(asset=meta.get(m, {}).get("asset"), family=meta.get(m, {}).get("family"), cycles=len(cs), open_cycle=any(c["stage"] != "CLOSED" for c in cs), scientific_failures=len(failed), cooling_until_ms=cooling, at_cycle_limit=len(cs) >= rule["max_cycles_per_parent"],
                      blocked=bool(reasons), reasons=reasons, latest=reading(cs[-1]["stage"], cs[-1]["outcome"]))
    return dict(available=True, reason=None, models=out)


def may_experiment(standing, model_id):
    """(allowed, reasons). A model the rehabilitation engine does not know is not blocked by it."""
    if not standing.get("available"):
        return False, [f"the rehabilitation engine's records cannot be read ({standing.get('reason')}); a model-level experiment waits rather than assume it is allowed"]
    s = standing["models"].get(model_id)
    return (True, []) if s is None or not s["blocked"] else (False, list(s["reasons"]))


def blocking(standing, assets):
    """The rehabilitation standings that stop an experiment concerning these assets' forecast models: [(model_id, reasons)]. A model whose asset is unknown is matched by nothing."""
    if not standing.get("available"):
        return [("(rehabilitation records)", [f"unreadable: {standing.get('reason')}"])]
    return [(m, s["reasons"]) for m, s in sorted(standing["models"].items()) if s["blocked"] and s.get("asset") in set(assets)]
