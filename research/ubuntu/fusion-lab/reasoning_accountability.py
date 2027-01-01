"""What the reasoning layer actually did, and what each model has earned. Read-only over the append-only brain_* tables; it writes nothing and calls nothing.

Operation mode is DERIVED from recorded events, never configured and never assumed, so a dashboard or a report cannot claim three-model deliberation when one model answered:

  THREE_MODEL_DELIBERATION / TWO_MODEL_DELIBERATION / SINGLE_MODEL_REVIEW   the number of distinct model identities with a VALID independent assessment
  DEFERRED_RESOURCE_LIMIT   nothing valid was produced and the last thing that happened was a resource, deadline or admission deferral
  UNAVAILABLE               no usable model or provider at all
  DETERMINISTIC_ONLY        no valid model output: the deterministic path stood alone (nothing ran, everything failed, or the request expired first)

Model accountability counts reliability facts (attempts, failures by kind, valid-output rate, downgrades, latency, memory). Whether a model's suggestions LED anywhere (an accepted experiment,
a replication, a skill) needs downstream outcomes this module cannot see, so those fields are reported as unavailable unless the caller supplies them; they are never estimated."""
import json
import statistics

THREE, TWO, ONE = "THREE_MODEL_DELIBERATION", "TWO_MODEL_DELIBERATION", "SINGLE_MODEL_REVIEW"
DEFERRED_MODE, UNAVAILABLE, DETERMINISTIC = "DEFERRED_RESOURCE_LIMIT", "UNAVAILABLE", "DETERMINISTIC_ONLY"
MODES = (THREE, TWO, ONE, DEFERRED_MODE, UNAVAILABLE, DETERMINISTIC)
VALID = ("VALID", "VALID_WITH_DOWNGRADES")
UNAVAILABLE_KINDS = ("DEFERRED_PROVIDER_UNAVAILABLE", "DEFERRED_MODEL_CHANGED")


def operation_mode(db, did):
    d = db.execute("SELECT 1 FROM brain_deliberations WHERE deliberation_id=?", (did,)).fetchone()
    if d is None:
        return dict(mode=DETERMINISTIC, reason="no deliberation was recorded; only the deterministic path ran", models_valid=0, models_attempted=0, independent_families=0, complete=True)
    valid = db.execute("SELECT a.model_key,m.family FROM brain_assessments a JOIN brain_models m ON m.model_key=a.model_key WHERE a.deliberation_id=? AND a.round=1 AND a.status IN (?,?)", (did, *VALID)).fetchall()
    keys = sorted({r["model_key"] for r in valid})
    fams = sorted({r["family"] for r in valid})
    attempted = db.execute("SELECT count(DISTINCT model_key) FROM brain_inference_events WHERE deliberation_id=? AND kind='STARTED'", (did,)).fetchone()[0]
    syn = db.execute("SELECT status FROM brain_syntheses WHERE deliberation_id=?", (did,)).fetchone()
    base = dict(models_valid=len(keys), models_attempted=attempted, independent_families=len(fams), complete=syn is not None)
    if keys:
        mode = {3: THREE}.get(len(keys), TWO if len(keys) == 2 else ONE) if len(keys) <= 3 else THREE
        note = f"{len(keys)} model identities produced a valid independent assessment, from {len(fams)} family(ies); agreement within one family is one confirmation"
        return dict(base, mode=mode, reason=note)
    last = db.execute("SELECT kind,status FROM brain_inference_events WHERE deliberation_id=? ORDER BY event_id DESC LIMIT 1", (did,)).fetchone()
    if last and last["kind"] == "NO_MODELS":
        return dict(base, mode=UNAVAILABLE, reason="no configured model was usable (not installed, disabled or the provider failed)")
    if last and last["kind"] == "DEFERRED":
        if last["status"] in UNAVAILABLE_KINDS:
            return dict(base, mode=UNAVAILABLE, reason=f"the provider or the approved model version was unavailable ({last['status']})")
        return dict(base, mode=DEFERRED_MODE, reason=f"the run was deferred ({last['status']}); no model output exists yet")
    if syn and syn["status"] == "EXPIRED":
        return dict(base, mode=DETERMINISTIC, reason="the request expired before any model ran; the deterministic path stood alone")
    if attempted:
        return dict(base, mode=DETERMINISTIC, reason=f"{attempted} model(s) were tried and none produced a valid assessment; the deterministic path stood alone")
    return dict(base, mode=DETERMINISTIC, reason="no model was tried; the deterministic path stood alone")


def model_accountability(db):
    """Reliability facts per model identity (id@digest) and role. A changed digest is a different row: nothing is inherited."""
    out = {}
    for m in db.execute("SELECT model_key,model_id,family FROM brain_models ORDER BY model_key"):
        out[m["model_key"]] = dict(model_id=m["model_id"], family=m["family"], roles={}, started=0, completed=0, failed={}, deferred={}, secs=[], mem=[])
    for e in db.execute("SELECT model_key,role,kind,status,seconds,peak_mem_mb FROM brain_inference_events WHERE model_key IS NOT NULL ORDER BY event_id"):
        r = out.get(e["model_key"])
        if r is None:
            continue
        if e["role"]:
            r["roles"][e["role"]] = r["roles"].get(e["role"], 0) + (1 if e["kind"] == "STARTED" else 0)
        if e["kind"] == "STARTED":
            r["started"] += 1
        elif e["kind"] == "COMPLETED":
            r["completed"] += 1
            if e["seconds"] is not None:
                r["secs"].append(e["seconds"])
            if e["peak_mem_mb"] is not None:
                r["mem"].append(e["peak_mem_mb"])
        elif e["kind"] == "FAILED":
            r["failed"][e["status"]] = r["failed"].get(e["status"], 0) + 1
        elif e["kind"] == "DEFERRED":
            r["deferred"][e["status"]] = r["deferred"].get(e["status"], 0) + 1
    assess = {}
    for a in db.execute("SELECT model_key,status,issues FROM brain_assessments"):
        s = assess.setdefault(a["model_key"], dict(total=0, valid=0, downgraded=0, issues=0))
        s["total"] += 1
        s["valid"] += a["status"] in VALID
        s["downgraded"] += a["status"] == "VALID_WITH_DOWNGRADES"
        try:
            s["issues"] += len(json.loads(a["issues"]))
        except ValueError:
            pass
    rows = {}
    for k, r in out.items():
        s = assess.get(k, dict(total=0, valid=0, downgraded=0, issues=0))
        rows[k] = dict(model_id=r["model_id"], family=r["family"], roles_started=r["roles"], attempts=r["started"], completed=r["completed"], failed=r["failed"], deferred=r["deferred"],
                       assessments=s["total"], valid_assessments=s["valid"], valid_output_rate=(s["valid"] / r["started"]) if r["started"] else None,
                       downgrade_rate=(s["downgraded"] / s["valid"]) if s["valid"] else None, issues_per_assessment=(s["issues"] / s["total"]) if s["total"] else None,
                       seconds_mean=statistics.mean(r["secs"]) if r["secs"] else None, seconds_max=max(r["secs"]) if r["secs"] else None,
                       peak_mem_mb_max=max(r["mem"]) if r["mem"] else None,
                       useful_suggestion_rate=None, replicated_suggestion_rate=None,
                       unavailable_reason="whether a model's suggestions led to accepted or replicated experiments needs downstream outcomes, which are supplied by promotion-lab, not recorded here")
    return rows


def value_by_mode(db, outcomes=None):
    """Compare deliberation modes. `outcomes` maps deliberation_id -> dict(accepted=int, replicated=int) from the experiment registry. Without it, counts are reported and value is UNAVAILABLE."""
    by = {m: dict(deliberations=0, accepted=0, replicated=0, with_outcomes=0) for m in MODES}
    for r in db.execute("SELECT deliberation_id FROM brain_deliberations ORDER BY deliberation_id"):
        did = r["deliberation_id"]
        b = by[operation_mode(db, did)["mode"]]
        b["deliberations"] += 1
        if outcomes and did in outcomes:
            b["with_outcomes"] += 1
            b["accepted"] += outcomes[did].get("accepted", 0)
            b["replicated"] += outcomes[did].get("replicated", 0)
    for m, b in by.items():
        b["accepted_per_deliberation"] = (b["accepted"] / b["with_outcomes"]) if b["with_outcomes"] else None
    return dict(by_mode=by, value_available=bool(outcomes),
                note=("matched by deliberation; the comparison is descriptive and is not a causal estimate of value" if outcomes
                      else "value is UNAVAILABLE: no downstream experiment outcomes were supplied, so only counts are reported"),
                automatic_role_reassignment=False)


def reasoning_view(db, now, limit=20):
    """The dashboard document: what ran, in which mode, what each model has done, and what is not known. Counts and statuses only: model text is never published.
    `has_run` says only that a deliberation was recorded. Whether the layer is switched on is a deployment setting this database does not record, so it is not claimed."""
    rows = db.execute("SELECT deliberation_id,purpose,opened_ms,expires_ms FROM brain_deliberations ORDER BY opened_ms DESC, deliberation_id DESC LIMIT ?", (limit,)).fetchall()
    items = []
    for r in rows:
        mode = operation_mode(db, r["deliberation_id"])
        syn = db.execute("SELECT status,body,usable_for_decision,at_ms FROM brain_syntheses WHERE deliberation_id=?", (r["deliberation_id"],)).fetchone()
        body = json.loads(syn["body"]) if syn else {}
        items.append(dict(deliberation_id=r["deliberation_id"], purpose=r["purpose"], opened_ms=r["opened_ms"], mode=mode["mode"], mode_reason=mode["reason"], models_valid=mode["models_valid"],
                          models_attempted=mode["models_attempted"], independent_families=mode["independent_families"], synthesis_status=syn["status"] if syn else None,
                          usable_for_decision=bool(syn["usable_for_decision"]) if syn else False, supported_observations=len(body.get("supported_observations", [])),
                          unresolved_disagreements=len(body.get("unresolved_disagreements", [])), rejected_claims=len(body.get("rejected_claims", [])),
                          proposed_experiments=len(body.get("proposed_experiments", [])), research_questions=len(body.get("research_questions", [])),
                          model_failures=len(body.get("model_failures", []))))
    total = db.execute("SELECT count(*) FROM brain_deliberations").fetchone()[0]
    return dict(status="OK" if items else "NO_DELIBERATIONS", has_run=total > 0, deliberations_total=total, deliberations=items,
                current_mode=items[0]["mode"] if items else DETERMINISTIC,
                current_mode_reason=items[0]["mode_reason"] if items else "no deliberation has been recorded; the deterministic path stands alone",
                models=model_accountability(db), value=value_by_mode(db), as_of_ms=now,
                advisory=dict(influences_decision=False, consensus_is_proof=False, note="model output is advisory: it proposes questions and experiments, never a trade, leverage, margin or threshold"),
                unknown=["whether model assistance improves research outcomes (needs accepted or replicated experiments to compare against)", "peak memory of the model server (only client-side timing is recorded)"])
