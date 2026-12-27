"""Structured failure memory.

Every unsuccessful candidate gets one immutable analysis built only from the evidence rows the engine already stored (screen, walk-forward,
prospective review). It records what was predicted, what was measured, why that is not enough, what else could explain it, and exactly what
would justify another experiment. It never writes a conclusion the numbers do not support."""
import json

from evolution import followup, registry
from stats import digest

SCIENTIFIC, INSUFFICIENT, NO_NEW_INFO, NO_ALLOWED = "SCIENTIFIC_FAILURE", "INSUFFICIENT_EVIDENCE", "NO_NEW_INFORMATION", "NO_ALLOWED_INTERVENTION"
DATA_QUALITY, INFRASTRUCTURE, DEFERRED = "DATA_QUALITY_FAILURE", "INFRASTRUCTURE_FAILURE", "RESOURCE_DEFERRED"

_BY_OUTCOME = {
    "REHABILITATION_REJECTED": SCIENTIFIC, "NO_MEASURABLE_IMPROVEMENT": SCIENTIFIC, "DEGRADED": SCIENTIFIC, "HISTORICAL_SCREEN_FAILED": SCIENTIFIC,
    "WALK_FORWARD_FAILED": SCIENTIFIC, "NO_CONFIRMED_IMPROVEMENT": SCIENTIFIC,
    "INSUFFICIENT_EVIDENCE": INSUFFICIENT, "INCONCLUSIVE": INSUFFICIENT, "NO_SUPPORTED_DIAGNOSIS": INSUFFICIENT,
    "NO_ALLOWED_INTERVENTION": NO_ALLOWED, "NO_NEW_INFORMATION": NO_NEW_INFO, "INTEGRITY_FAILURE": DATA_QUALITY}

KIND = {"HISTORICAL_BACKTEST": "HISTORICAL_SCREEN", "WALK_FORWARD": "WALK_FORWARD", "INDEPENDENT_COMPARISON": "PROSPECTIVE_SHADOW"}


def expected_gain(stage, proto):
    """The success threshold of the stage that rejected the candidate, read from the frozen protocol (never restated here)."""
    return proto["historical"]["min_screen_gain"] if stage == "HISTORICAL_BACKTEST" else proto["margin"]


def classify_outcome(outcome):
    """Failure class of a cycle or candidate outcome; None for a success or an outcome that is not a failure."""
    return _BY_OUTCOME.get(outcome)


def counts_toward_pause(outcome, policy):
    return classify_outcome(outcome) in policy["counts_toward_repeated_failure_pause"]


def _load(db, sql, args):
    r = db.execute(sql, args).fetchone()
    return json.loads(r[0]) if r else None


def _measured(db, candidate_id, stage):
    """The paired summary and supporting figures at the stage the candidate failed, taken from immutable stored evidence."""
    hist = _load(db, "SELECT result FROM historical_backtests WHERE candidate_id=? AND period='screen'", (candidate_id,))
    wf = _load(db, "SELECT result FROM walk_forward_results WHERE candidate_id=? AND fold=-1", (candidate_id,))
    rev = _load(db, "SELECT body FROM statistical_reviews WHERE candidate_id=? ORDER BY reviewed_ms DESC LIMIT 1", (candidate_id,))
    out = dict(summary=None, holdout=None, reasons=[], folds=None, review=None, segments=None)
    if stage == "HISTORICAL_BACKTEST" and hist:
        per = hist.get("periods") or {}
        out.update(summary=per.get("selection") or per.get("development"), holdout=hist.get("holdout"), reasons=hist.get("reasons") or [],
                   segments=hist.get("segments"))
    elif stage == "WALK_FORWARD" and wf:
        out.update(summary=wf.get("pooled"), reasons=wf.get("reasons") or [], folds=wf.get("positive_fold_fraction"))
        if hist:
            out["holdout"] = hist.get("holdout")
    elif stage == "INDEPENDENT_COMPARISON" and rev:
        out.update(summary=rev.get("summary"), reasons=rev.get("reasons") or [], review=dict(
            p_improvement=rev.get("p_improvement"), p_deterioration=rev.get("p_deterioration"), interval=rev.get("interval"),
            labels_by_block=rev.get("labels_by_block"), protected_failures=rev.get("protected_failures")))
    return out


def _protected(reasons, review):
    names = [r.split(": ", 1)[1] for r in reasons if r.startswith("protected metric worsened")]
    return sorted(set(names) | set((review or {}).get("protected_failures") or []))


def _alternatives(spec, s, holdout, protected, proto, folds, margin, min_regime_n=60):
    alts = []
    gain, ci = s.get("gain"), s.get("interval")
    includes_zero = bool(ci) and ci[0] <= 0 <= ci[1]
    if gain is not None and gain < 0 and spec["strategy"] in followup.POSTHOC_CALIBRATIONS:
        alts.append(dict(code="DIAGNOSIS_MISSPECIFIED", supported=None, text="the correction made predictions worse, so the original diagnosis may not describe the model's real error"))
    if gain is not None and 0 <= gain < margin:
        alts.append(dict(code="EFFECT_BELOW_MARGIN", supported=includes_zero or None, text="any true effect may be smaller than the success margin"))
    if holdout and holdout.get("available") and holdout.get("gain") is not None and holdout["gain"] < 0 and (gain or 0) > 0:
        alts.append(dict(code="OVERFIT_TO_SELECTION", supported=True, text="the selection period improved but the independent holdout deteriorated"))
    dim, items = followup._heterogeneous(s.get("regimes"), min_regime_n)
    if dim:
        alts.append(dict(code="REGIME_SPECIFIC_EFFECT", supported=True, text=f"the effect differs in sign across {dim} conditions: {items}"))
    cov = s.get("coverage")
    if cov is not None and cov < proto["shadow"]["min_coverage"]:
        alts.append(dict(code="COVERAGE_TOO_LOW", supported=True, text=f"coverage {cov:.2f} is below the required {proto['shadow']['min_coverage']}"))
    for p in protected:
        alts.append(dict(code="PROTECTED_METRIC_TRADE_OFF", supported=True, text=f"improving the primary metric worsened {p}"))
    if folds is not None and folds < proto["historical"]["min_positive_fold_fraction"]:
        alts.append(dict(code="UNSTABLE_ACROSS_FOLDS", supported=True, text=f"only {folds:.0%} of walk-forward folds improved"))
    if includes_zero:
        alts.append(dict(code="STATISTICAL_NOISE", supported=None, text="the confidence interval includes zero; the observed difference may be chance"))
    return alts


def analyze(db, now, *, candidate, verdict, stage, reason, hypothesis, proto, policy, labeled_total, context, refit_supported, followup_depth=0):
    """Build and store the analysis for one ended candidate. Returns the stored record (idempotent per candidate)."""
    cid = candidate["candidate_id"]
    existing = db.execute("SELECT * FROM failure_analyses WHERE candidate_id=?", (cid,)).fetchone()
    if existing:
        return dict(existing, detail=json.loads(existing["detail"]), recommended=json.loads(existing["recommended"]))
    spec = json.loads(candidate["config"])
    m = _measured(db, cid, stage)
    s = m["summary"] or {}
    holdout, reasons = m["holdout"], m["reasons"]
    protected = _protected(reasons, m["review"])
    cls = classify_outcome(verdict) or SCIENTIFIC
    kind = KIND.get(stage, "UNSPECIFIED")
    gain = s.get("gain")
    margin = expected_gain(stage, proto)
    direction = None if gain is None else ("DETERIORATION" if gain < 0 else "NO_CHANGE" if gain == 0 else "IMPROVEMENT_BELOW_MARGIN" if gain < margin else "IMPROVEMENT")
    independent = (holdout or {}).get("n") if (holdout or {}).get("available") else 0
    if cls == SCIENTIFIC and not s:
        cls = INSUFFICIENT                       # a failure with no recorded measurement is not a scientific conclusion
    recs = followup.recommend(spec, s, stage=stage, holdout=holdout, protected=protected, folds=m["folds"], verdict=verdict, proto=proto, policy=policy,
                              refit_supported=refit_supported, expected=margin) if cls == SCIENTIFIC or cls == INSUFFICIENT else []
    detail = dict(
        parent=dict(model_id=candidate["model_id"], parent_version=candidate["parent_version"]), attempted=spec, hypothesis=(hypothesis or {}).get("weakness"),
        why_attempted=(hypothesis or {}).get("modification"), expected_improvement=margin, actual_improvement=gain, direction=direction,
        magnitude=None if gain is None else abs(gain), shortfall_to_margin=None if gain is None else margin - gain, failed_criteria=reasons,
        confidence_interval=s.get("interval"), coverage=s.get("coverage"), sample=dict(n=s.get("n"), first_slot=s.get("first_slot"), last_slot=s.get("last_slot")),
        independent_evidence_count=independent, selection_reused_across_candidates=candidate["family_size"],
        protected_metric_changes=dict(failed=protected, logloss_gain=s.get("logloss_gain"), bias_parent=s.get("bias_parent"), bias_candidate=s.get("bias_candidate")),
        regime_gains=s.get("regimes"), evidence_kind=kind, holdout=holdout, prospective=m["review"], stage=stage, closing_reason=reason,
        alternative_explanations=_alternatives(spec, s, holdout, protected, proto, m["folds"], margin), context=context, followup_depth=followup_depth,
        reconsideration=registry.reconsideration_condition(labeled_total),
        historical_is_not_confirmation=kind != "PROSPECTIVE_SHADOW")
    aid = "F-" + digest([cid, stage])[:16]
    db.execute("INSERT OR IGNORE INTO failure_analyses VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (aid, cid, candidate["model_id"], candidate["parent_version"], (hypothesis or {}).get("hypothesis_id"), cls, stage, kind,
                json.dumps(detail, sort_keys=True, default=str), json.dumps(recs, sort_keys=True), policy["version"], now))
    return dict(analysis_id=aid, candidate_id=cid, failure_class=cls, stage=stage, evidence_kind=kind, detail=detail, recommended=recs)
