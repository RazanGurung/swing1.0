"""The historical experiment contract: how a research question asks the replay engine for an experiment, and what comes back.

This module owns the CONTRACT and its guarantees, not the execution: the executor is the replay engine (replay-lab) or any callable with the same interface. What is guaranteed here, whichever executor
runs it:
  * a request is refused before anything runs if it reaches the sealed holdout, uses a leverage above 20x, trains on data later than it evaluates, or asks for evidence the archive cannot supply at
    the level it requires (a candle-bounded estimate is NEVER presented as an execution-grade one, and never satisfies a protocol that requires actual executed positions);
  * an experiment has a semantic identity (what it asks, not what it is called): asking the same question twice returns the first result instead of running or counting twice;
  * registration happens BEFORE execution and the result is appended after it, so a crash between the two is recovered by running once and only once;
  * a result can never authorise anything: promotion_eligible and authorises_production are constants (False); a historical result is selection-exposed for the population it was designed on;
  * the request records where it came from (origin), so an experiment someone suggested is never reported as one the system discovered."""
import json

from .. import db as DB
from ..config import digest, dump
from . import store as ST
from . import contract as K

VERSION = "historical-experiment-v1"
BOUNDARIES = dict(source_start=119892, discovery_start=122142, discovery_stop_exclusive=123878, sealed_holdout_start=123894)
MAX_LEVERAGE = 20

FIELDS = ("experiment_id", "source_question_id", "parent_failure_id", "candidate_id", "incumbent_policy", "challenger_policy", "affected_assets", "historical_population", "required_features",
          "required_evidence_level", "forecast_sources", "decision_parameters", "portfolio_mode", "training_cutoff", "evaluation_cutoff", "cost_assumptions", "statistical_protocol", "compute_budget", "origin")
RESPONSE_FIELDS = ("experiment_status", "population_digest", "eligible_opportunity_count", "matched_opportunity_count", "independent_opportunity_count", "excluded_opportunity_count", "exclusion_reasons",
                   "prediction_metrics", "decision_metrics", "financial_metrics", "risk_metrics", "behavioral_effect", "evidence_class", "statistical_uncertainty", "limitations", "reproducibility_digest",
                   "next_eligible_action")

# what the archive can supply, by requirement. Missing from this map means unknown, which is refused rather than assumed available.
EVIDENCE_LEVELS = ("CANDLE_BOUNDED_ESTIMATE", "POSITION_SPECIFIC_SIMULATION", "ACTUAL_EXECUTION")
NEEDS_EXECUTION_GRADE = ("POSITION_SPECIFIC_SIMULATION", "INTRABAR_MARKS", "ORDER_BOOK_DEPTH", "FUNDING_OBSERVATIONS")
DEFAULT_AVAILABLE = frozenset({"HISTORICAL_FORECASTS", "DECISION_TRACES", "CANDLE_OUTCOMES", "PORTFOLIO_STATE"})


class ExperimentRefused(Exception):
    def __init__(self, reasons):
        super().__init__("; ".join(reasons))
        self.reasons = list(reasons)


def validate(req, boundaries=BOUNDARIES):
    errs = [f"missing field {f}" for f in FIELDS if f not in req]
    if errs:
        return errs
    sealed = boundaries["sealed_holdout_start"]
    pop = req["historical_population"]
    if not isinstance(pop, dict) or "first_slot" not in pop or "last_slot" not in pop:
        errs.append("historical_population needs first_slot and last_slot")
    else:
        if pop["last_slot"] >= sealed or req["evaluation_cutoff"] >= sealed:
            errs.append(f"the range reaches the sealed holdout (slot {sealed} and later is never read)")
        if pop["first_slot"] < boundaries["source_start"]:
            errs.append("the range starts before the recorded source")
        if pop["first_slot"] > pop["last_slot"]:
            errs.append("the range is empty")
    if req["training_cutoff"] > req["evaluation_cutoff"]:
        errs.append("the training cutoff is later than the evaluation cutoff (future information)")
    for name in ("incumbent_policy", "challenger_policy"):
        lev = (req[name] or {}).get("leverage_range") if isinstance(req[name], dict) else None
        if lev and (min(lev) < 1 or max(lev) > MAX_LEVERAGE):
            errs.append(f"{name}: leverage outside 1..{MAX_LEVERAGE}")
    for k, v in (req["decision_parameters"] or {}).items():
        if "leverage" in k and isinstance(v, (int, float)) and not 0 <= v <= MAX_LEVERAGE:
            errs.append(f"decision parameter {k}={v} exceeds the {MAX_LEVERAGE}x ceiling")
    if req["required_evidence_level"] not in EVIDENCE_LEVELS:
        errs.append(f"unknown evidence level {req['required_evidence_level']!r}")
    if req["origin"] not in K.ORIGINS:
        errs.append(f"unknown origin {req['origin']!r}")
    return errs


def assess(req, available=DEFAULT_AVAILABLE):
    """Can the archive support this request at the level it requires? Never upgrades the level; a request that explicitly accepts a candle-bounded estimate gets one, labelled as such."""
    need = set(req["required_features"])
    missing = sorted(f for f in need if f not in available)
    needs_exec = sorted(need & set(NEEDS_EXECUTION_GRADE))
    level_wanted = req["required_evidence_level"]
    out = dict(version=VERSION, requested_level=level_wanted, missing=missing, execution_grade_features_requested=needs_exec,
               protocol_assessment=dict(stored_trade_requirement="NOT_EVALUATED_BY_THIS_EXPERIMENT",
                                        note="a historical comparison never satisfies a rule that requires actual executed positions; that rule is neither lowered nor bypassed"))
    if level_wanted != "CANDLE_BOUNDED_ESTIMATE" or needs_exec:
        unmet = [f for f in needs_exec if f not in available] + (["EXECUTION_GRADE_EVIDENCE"] if level_wanted != "CANDLE_BOUNDED_ESTIMATE" and not (available & set(NEEDS_EXECUTION_GRADE)) else [])
        if unmet:
            return dict(out, can_run=False, evidence_level=None, status="INCOMPATIBLE_EVIDENCE", blockers=sorted(set(unmet) | set(missing)),
                        reason="the archive for this period has candles only; this request needs more and the level is not lowered silently")
    if missing:
        return dict(out, can_run=False, evidence_level=None, status="MISSING_EVIDENCE", blockers=missing, reason="required inputs are not in the archive")
    return dict(out, can_run=True, evidence_level="CANDLE_BOUNDED_ESTIMATE", status="RUNNABLE", blockers=[], reason=None, confirmable=False)


def identity(req):
    """What the experiment asks, independent of its name, of who asked and when."""
    return digest(dict(incumbent=req["incumbent_policy"], challenger=req["challenger_policy"], assets=sorted(req["affected_assets"]), population=req["historical_population"], features=sorted(req["required_features"]),
                       level=req["required_evidence_level"], sources=sorted(req["forecast_sources"]), params=req["decision_parameters"], mode=req["portfolio_mode"], training=req["training_cutoff"],
                       evaluation=req["evaluation_cutoff"], costs=req["cost_assumptions"], protocol=req["statistical_protocol"]))[:20]


def make_request(*, question, failure=None, incumbent, challenger, assets, first_slot, last_slot, features, level="CANDLE_BOUNDED_ESTIMATE", sources=("RAW_MEMBERS",), params=None, mode="CONTINUOUS_PORTFOLIO",
                 training_cutoff=None, costs=None, protocol="matched-chronological-v1", budget=None, origin="AUTONOMOUS_FAILURE_FOLLOW_UP", candidate_id=None):
    req = dict(experiment_id=None, source_question_id=question, parent_failure_id=failure, candidate_id=candidate_id, incumbent_policy=incumbent, challenger_policy=challenger, affected_assets=list(assets),
               historical_population=dict(first_slot=first_slot, last_slot=last_slot), required_features=list(features), required_evidence_level=level, forecast_sources=list(sources),
               decision_parameters=params or {}, portfolio_mode=mode, training_cutoff=training_cutoff if training_cutoff is not None else first_slot, evaluation_cutoff=last_slot,
               cost_assumptions=costs or {"fee": "protocol", "slippage": "protocol", "funding": "NOT_OBSERVED"}, statistical_protocol=protocol, compute_budget=budget or dict(max_events=1_000_000), origin=origin)
    req["experiment_id"] = "HX-" + identity(req)
    return req


def _response(status, **kw):
    r = {k: None for k in RESPONSE_FIELDS}
    r.update(dict(experiment_status=status, exclusion_reasons=[], limitations=[]), **kw)
    r["promotion_eligible"] = False
    r["authorises_production"] = False
    return r


EXECUTOR_ACTIONS = ("CLOSE_NOT_REPLICATED", "PROCEED_TO_CORRECTION", "COLLECT_MORE_EVIDENCE", "INVESTIGATE_BINDING_BLOCKER", "TRY_ALTERNATIVE_EXPLANATION", "REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION")


def normalise(raw, assessment):
    """Make any executor's answer fit the contract. Nothing the executor claims can switch on promotion or production influence."""
    r = _response(raw.get("experiment_status", "COMPLETED"))
    for k in RESPONSE_FIELDS:
        if k in raw:
            r[k] = raw[k]
    r["evidence_class"] = "CANDLE_BOUNDED_ESTIMATE" if assessment.get("evidence_level") == "CANDLE_BOUNDED_ESTIMATE" else r["evidence_class"]
    r["limitations"] = list(r["limitations"] or []) + ["selection-exposed: designed on this population, so it cannot confirm a correction", "candle-bounded: an interval, not an execution result"]
    r["reproducibility_digest"] = r["reproducibility_digest"] or digest(dump({k: r[k] for k in RESPONSE_FIELDS if k != "reproducibility_digest"}))[:20]
    be, fm = r.get("behavioral_effect"), r.get("financial_metrics") or {}
    asked = r["next_eligible_action"]
    if r["experiment_status"] != "COMPLETED":
        r["next_eligible_action"] = asked or "RECORD_FAILURE_AND_CHOOSE_ALTERNATIVE"
    elif asked in EXECUTOR_ACTIONS:
        r["next_eligible_action"] = asked                                 # an executor may only name a research step from this closed list; it can never name promotion
    elif be in ("NONE", "NO_BEHAVIORAL_EFFECT"):
        r["next_eligible_action"] = "INVESTIGATE_BINDING_BLOCKER"
    elif fm.get("net_vs_incumbent") is not None and fm["net_vs_incumbent"] <= 0:
        r["next_eligible_action"] = "TRY_ALTERNATIVE_EXPLANATION"
    else:
        r["next_eligible_action"] = "REGISTER_PROSPECTIVE_SHADOW_NOT_PROMOTION"
    return r


# ---- persistence and the whole path --------------------------------------------------------------------------------------------------------------------------------------------
def _store(db, now, req, population_digest=None):
    rid = digest(req["experiment_id"])[:16]
    db.execute("INSERT OR IGNORE INTO ev_experiment_requests(experiment_id,research_id,source_question_id,parent_failure_id,origin,request_digest,population_digest,request,created_ms) VALUES(?,?,?,?,?,?,?,?,?)",
               (req["experiment_id"], rid, req["source_question_id"], req["parent_failure_id"], req["origin"], identity(req), population_digest, dump(req), now))


def result_of(db, experiment_id):
    r = db.execute("SELECT response,status,at_ms FROM ev_experiment_results WHERE experiment_id=? ORDER BY result_id DESC LIMIT 1", (experiment_id,)).fetchone()
    return None if r is None else dict(json.loads(r["response"]), recorded_status=r["status"], recorded_ms=r["at_ms"])


def record_failure(db, now, req, reason, status="EXECUTION_FAILED"):
    """The bounded-retry limit was reached: the failure itself is the recorded result, so the research can choose a different experiment instead of retrying forever."""
    resp = _response(status, limitations=[reason], next_eligible_action="RECORD_FAILURE_AND_CHOOSE_ALTERNATIVE")
    with DB.tx(db):
        _store(db, now, req)
        db.execute("INSERT OR IGNORE INTO ev_experiment_results(experiment_id,status,at_ms,response) VALUES(?,?,?,?)", (req["experiment_id"], status, now, dump(resp)))
    ST.remember(db, now, "EXPERIMENT", req["experiment_id"], "FAILED", reason[:300], None, "a different experiment or new capability", req["source_question_id"])
    return dict(resp, executed=False)


def pending(db):
    """Requests registered but never answered: the work a crash left behind."""
    return [json.loads(r["request"]) for r in db.execute("SELECT request FROM ev_experiment_requests q WHERE NOT EXISTS(SELECT 1 FROM ev_experiment_results r WHERE r.experiment_id=q.experiment_id) ORDER BY created_ms,experiment_id")]


def run(db, now, req, executor, available=DEFAULT_AVAILABLE, boundaries=BOUNDARIES):
    """validate -> assess -> register -> (execute) -> record. Returns the response. Asking the same question again returns the recorded answer without executing."""
    errs = validate(req, boundaries)
    if errs:
        raise ExperimentRefused(errs)
    prior = db.execute("SELECT experiment_id FROM ev_experiment_requests WHERE request_digest=?", (identity(req),)).fetchone()
    if prior:
        done = result_of(db, prior[0])
        if done is not None:
            return dict(done, duplicate_of=prior[0], executed=False)
    a = assess(req, available)
    if not a["can_run"]:
        resp = _response(a["status"], limitations=[a["reason"]], next_eligible_action="RECORD_MISSING_CAPABILITY", exclusion_reasons=a["blockers"])
        resp["assessment"] = a
        with DB.tx(db):
            _store(db, now, req)
            db.execute("INSERT OR IGNORE INTO ev_experiment_results(experiment_id,status,at_ms,response) VALUES(?,?,?,?)", (req["experiment_id"], a["status"], now, dump(resp)))
        ST.remember(db, now, "EXPERIMENT", req["experiment_id"], a["status"], a["reason"] or "", None, "the missing capability or evidence becomes available", req["source_question_id"])
        return dict(resp, executed=False)
    with DB.tx(db):
        _store(db, now, req)                                              # registered BEFORE it runs: a crash now leaves a request without a result, which the next call runs once
    raw = executor(req)
    resp = normalise(raw, a)
    with DB.tx(db):
        db.execute("INSERT OR IGNORE INTO ev_experiment_results(experiment_id,status,at_ms,response) VALUES(?,?,?,?)", (req["experiment_id"], resp["experiment_status"], now, dump(resp)))
    outcome = "FAILED" if resp["next_eligible_action"] in ("INVESTIGATE_BINDING_BLOCKER", "TRY_ALTERNATIVE_EXPLANATION", "RECORD_FAILURE_AND_CHOOSE_ALTERNATIVE") else "INCONCLUSIVE"
    ST.remember(db, now, "EXPERIMENT", req["experiment_id"], outcome, resp["next_eligible_action"], None, "new independent evidence or a different hypothesis", req["source_question_id"])
    return dict(resp, executed=True)
